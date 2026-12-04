"""Small Anthropic transport check, separate from benchmark and parity scores."""
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from inspect_ai.model import ChatMessageUser, GenerateConfig, get_model
from inspect_ai.tool import ToolDef, ToolFunction, ToolInfo, tool_with

from .source import upstream
from .token_counting import configure_token_counting, count_settings

PROBE_CHECKS = ('automatic_streaming', 'forced_nonstreaming', 'forced_streaming')
REQUEST_TIMEOUT_SEC = 180


def check_plan(selected_check=None):
    if selected_check is not None and selected_check not in PROBE_CHECKS:
        raise ValueError('Unknown probe check')
    plan = [
        ('automatic_streaming', True, 'auto', 64),
        ('forced_nonstreaming', False, ToolFunction('submit_answer'), 256),
        ('forced_streaming', True, ToolFunction('submit_answer'), 256),
    ]
    return [row for row in plan if selected_check is None or row[0] == selected_check]


def submission_tool(source_dir):
    original = upstream(source_dir)
    from bench.solver.submission import submit_answer
    definition = ToolDef(tool_with(submit_answer(), description=original.SUBMIT_DESCRIPTION))
    return ToolInfo(name=definition.name, description=definition.description,
                    parameters=definition.parameters)


async def probe(settings, api_key, destination, *, selected_check=None):
    """Three fresh conversations; no chess scoring, continuation or compaction claims."""
    plan = check_plan(selected_check)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    report_path = destination / 'result.json'
    result = {
        'kind': 'api_compatibility_only', 'status': 'incomplete',
        'model': settings['model'], 'base_url': settings['base_url'],
        'counts_as_parity': False, 'sdk_retries': 0,
        'requested_output_token_caps': [row[3] for row in plan], 'checks': [],
        'requested_checks': [row[0] for row in plan],
        'coverage': 'full_probe' if selected_check is None else 'single_check',
        'request_timeout_sec': REQUEST_TIMEOUT_SEC,
        'not_covered': ['upstream qa_agent loop', 'multi-turn thinking replay', 'context compaction'],
        'token_counting': count_settings(settings.get('token_count_mode', 'provider')),
    }
    stage = 'source'
    started = time.monotonic()
    stage_started = started
    active_row = None

    def persist():
        result['active_stage'] = stage
        result['elapsed_sec'] = round(time.monotonic() - started, 3)
        result['updated_at'] = datetime.now(timezone.utc).isoformat()
        temporary = report_path.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(result, indent=2) + '\n')
        temporary.replace(report_path)

    persist()
    try:
        tool = submission_tool(settings.get('source_dir'))
        messages = [ChatMessageUser(content=(
            'This is an API connectivity check, not a chess puzzle. '
            'Call submit_answer with the string b1c3. Do not analyze a chess position.'
        ))]
        for stage, streaming, choice, cap in plan:
            stage_started = time.monotonic()
            active_row = None
            persist()
            print(f'Probe {stage}: starting (timeout {REQUEST_TIMEOUT_SEC}s, output cap {cap}).', flush=True)
            async with get_model(settings['model'], base_url=settings['base_url'],
                                 api_key=api_key, streaming=streaming, max_retries=0,
                                 memoize=False) as model:
                mode = settings.get('token_count_mode', 'provider')
                configure_token_counting(model, mode, destination / 'token-counts.jsonl')
                if mode == 'local' and 'provider count_tokens endpoint' not in result['not_covered']:
                    result['not_covered'].append('provider count_tokens endpoint')
                async with asyncio.timeout(REQUEST_TIMEOUT_SEC):
                    if not result['checks']:
                        count = await model.api.count_tokens(messages)
                        if not isinstance(count, int) or count < 1:
                            raise RuntimeError('Invalid count_tokens response')
                        result['checks'].append({'check': 'local_token_estimate' if mode == 'local' else 'provider_count_tokens', 'status': 'passed',
                                                 'input_tokens': count})
                        persist()
                        print(f'Counting check passed ({mode}). Waiting for {stage} response...', flush=True)
                    active_row = {'check': stage, 'streaming': streaming,
                                  'max_tokens': cap, 'status': 'running'}
                    result['checks'].append(active_row)
                    persist()
                    # Direct provider call deliberately sends forced tool_choice instead
                    # of assuming a small max_tokens will make qa_agent force an answer.
                    returned = await model.api.generate(
                        messages, [tool], choice, GenerateConfig(max_tokens=cap, max_retries=0)
                    )
                    output = returned[0] if isinstance(returned, tuple) else returned
                    calls = output.message.tool_calls or []
                    active_row.update(stop_reason=output.stop_reason,
                                      output=output.model_dump(mode='json'), status='passed',
                                      elapsed_sec=round(time.monotonic() - stage_started, 3))
                    if choice != 'auto' and (
                        output.stop_reason == 'max_tokens'
                        or not any(call.function == 'submit_answer' and not call.parse_error
                                   and call.arguments.get('answer') == 'b1c3' for call in calls)
                    ):
                        active_row['status'] = 'failed'
                        raise RuntimeError('Forced request did not return the requested complete tool call')
                    persist()
                    print(f'Probe {stage}: passed in {active_row["elapsed_sec"]:.1f}s.', flush=True)
        result['status'] = 'complete'
    except (Exception, KeyboardInterrupt, asyncio.CancelledError) as error:
        result['failed_stage'] = stage
        # Error bodies can echo request headers. Store type/status, never a raw body.
        result['error_type'] = type(error).__name__
        result['http_status'] = getattr(error, 'status_code', None)
        if active_row is not None:
            active_row.update(status='failed', error_type=type(error).__name__,
                              elapsed_sec=round(time.monotonic() - stage_started, 3))
        raise
    finally:
        persist()
    return result


def run_probe(settings, root, execute, get_key, *, selected_check=None):
    plan = check_plan(selected_check)
    if not execute:
        print(f"Plan only: {settings.get('token_count_mode', 'provider')} counting check plus {[row[0] for row in plan]}, output caps {[row[3] for row in plan]}. Add --execute to use the API.")
        return
    if settings['model'] != 'anthropic/claude-haiku-5-5':
        raise ValueError('This compatibility probe is for the configured Haiku 5.5 model')
    key = get_key()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination = root / ('api-probe-' + stamp)
    try:
        asyncio.run(probe(settings, key, destination, selected_check=selected_check))
    except Exception as error:
        status = getattr(error, 'status_code', None)
        detail = f'HTTP {status}' if status else type(error).__name__
        raise RuntimeError(f'API check failed ({detail}); see {destination / "result.json"}') from None
    label = 'Selected API check complete (not the full probe)' if selected_check else 'API check complete'
    print(f'{label}. This is not a parity result. Details: {destination / "result.json"}')
