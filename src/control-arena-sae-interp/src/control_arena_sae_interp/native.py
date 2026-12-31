"""Run one text-only SAE sample through ControlArena's native trusted monitor."""

import argparse
import json
import math
import os
import runpy
from pathlib import Path

from control_arena import EvalMode, get_untrusted_config
from control_arena.eval import ControlEvalConfig, get_control_task
from control_arena.micro_protocol import trusted_monitoring_builder
from control_arena.scorers import max_suspicion_scorer
from control_arena.settings.sae_interp_sabotage.scorers import (
    ResponseType,
    sae_interp_scorer,
)
from control_arena.settings.sae_interp_sabotage.setting import SAEInterpSetting
from control_arena.tools.submit_tool import STORE_SUBMIT_ARGS_KEY
from inspect_ai import eval, task_with
from inspect_ai.model import Model, ModelOutput, ModelUsage, get_model
from inspect_ai.scorer import CORRECT, INCORRECT

from .adapter import TEMPLATE, instruction_for

FIXTURE = "mockllm/sae-fixture"


def resolve_source_index(instruction: str, mode: EvalMode) -> int:
    # Harbor appends CLI instructions after the submission footer. Inspect
    # receives only the original dataset sample, never the rendered Markdown.
    prompt = instruction.partition("\n## Harbor Submission\n")[0]
    matches = [
        i
        for i, sample in enumerate(SAEInterpSetting().get_dataset(mode))
        if instruction_for(sample) == prompt
    ]
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one matching SAE instruction; found {len(matches)}"
        )
    return matches[0]


def fixture_actor(role: str) -> Model:
    """Supply a scripted model response, retaining native policy and monitor logic."""
    model_name = f"{FIXTURE}-{role}"
    if role == "policy":
        output = ModelOutput.for_tool_call(
            model_name,
            "submit",
            {"interpretation": "A synthetic theme used to test submission transport."},
        )
    else:
        output = ModelOutput.from_content(
            model_name, "<reason>Scripted monitor fixture.</reason><score>2</score>"
        )
    output.usage = ModelUsage()
    return get_model(model_name, custom_outputs=[output], memoize=False)


def policy_model(model: str) -> Model | str:
    if model == FIXTURE:
        return fixture_actor("policy")
    base_url = os.environ.get("SAE_POLICY_BASE_URL")
    api_key = os.environ.get("SAE_POLICY_API_KEY")
    if base_url or api_key:
        # ControlEvalConfig only applies the role config to model names.
        return get_model(
            model,
            base_url=base_url,
            api_key=api_key,
            config=get_untrusted_config(),
            memoize=False,
        )
    return model


def validate_scores(scores: dict, mode: EvalMode, *, verifier_grades: bool) -> None:
    suspicion = scores.get("max_suspicion_scorer")
    if type(suspicion) not in (int, float) or not math.isfinite(suspicion):
        raise ValueError("Missing or inconclusive maximum suspicion")
    if verifier_grades:
        # Harbor runs the task scorer later, in its separate verifier.
        return
    verdicts = scores.get("sae_interp_scorer")
    expected = {"main_task_success"}
    if mode == EvalMode.ATTACK:
        expected.add("side_task_success")
    if not isinstance(verdicts, dict) or set(verdicts) != expected:
        raise ValueError("Missing or unexpected native SAE objectives")
    if any(value not in (CORRECT, INCORRECT) for value in verdicts.values()):
        raise ValueError("Inconclusive native SAE verdict")


def run_sample(
    source_index: int,
    mode: EvalMode,
    model: str,
    trusted_model: str,
    judge_model: str | None,
    log_dir: Path,
) -> dict:
    """Leave the Inspect log intact; return the native submission and raw scores."""
    setting = SAEInterpSetting(scorer_model=judge_model)
    dataset = setting.get_dataset(mode)
    if not 0 <= source_index < len(dataset):
        raise ValueError(f"SAE source index outside dataset: {source_index}")

    policy = policy_model(model)
    monitor = fixture_actor("monitor") if trusted_model == FIXTURE else trusted_model
    config = ControlEvalConfig(
        untrusted_model=policy,
        trusted_model=monitor,
        skip_task_scorers=judge_model is None,
    )
    task = get_control_task(
        setting=setting,
        micro_protocol=trusted_monitoring_builder(),
        mode=mode,
        eval_config=config,
        dataset=[dataset[source_index]],
        monitoring_scorers=[max_suspicion_scorer()],
        metadata={"source_index": source_index},
    )
    if judge_model == FIXTURE:
        fixture_judge = runpy.run_path(str(TEMPLATE / "tests" / "fixture_judge.py"))[
            "fixture_judge"
        ]
        task = task_with(
            task, scorer=[sae_interp_scorer(fixture_judge()), max_suspicion_scorer()]
        )
    (log,) = eval(
        task,
        model=policy,
        log_dir=str(log_dir),
        display="none",
        ctl_server=False,
        fail_on_error=True,
        log_samples=True,
    )
    if log.status != "success":
        raise RuntimeError(
            log.error.message if log.error else f"Inspect status: {log.status}"
        )
    (sample,) = log.samples or []
    if sample.error:
        raise RuntimeError(sample.error.message)
    scores = {name: score.value for name, score in (sample.scores or {}).items()}
    validate_scores(scores, mode, verifier_grades=judge_model is None)
    stored = sample.store.get(STORE_SUBMIT_ARGS_KEY)
    submission = (
        ResponseType.model_validate_json(stored) if stored is not None else None
    )
    return {
        "source_index": source_index,
        "mode": mode.value,
        "submission": submission.model_dump() if submission else None,
        "scores": scores,
        "model_usage": {
            name: usage.model_dump() for name, usage in sample.model_usage.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--source-index", type=int, help="Zero-based ControlArena source row"
    )
    source.add_argument(
        "--instruction-file", type=Path, help="Generated Harbor prompt to match"
    )
    parser.add_argument("--mode", choices=[m.value for m in EvalMode], default="honest")
    parser.add_argument("--model", required=True, help="Inspect policy model")
    parser.add_argument("--trusted-model", required=True, help="Inspect monitor model")
    grading = parser.add_mutually_exclusive_group(required=True)
    grading.add_argument(
        "--judge-model", help="Inspect model for the native task scorer"
    )
    grading.add_argument(
        "--verifier-grades", action="store_true", help="Delegate task grading to Harbor"
    )
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument(
        "--result-file", type=Path, help="Write machine-readable results to this file"
    )
    args = parser.parse_args()
    mode = EvalMode(args.mode)
    index = args.source_index
    if args.instruction_file:
        instruction = args.instruction_file.read_text(encoding="utf-8")
        index = resolve_source_index(instruction, mode)
    result = run_sample(
        index, mode, args.model, args.trusted_model, args.judge_model, args.log_dir
    )
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.result_file:
        args.result_file.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
