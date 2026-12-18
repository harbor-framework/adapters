"""Start the released sandbox entrypoint and agent harness inside a Harbor trial."""

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError


SANDBOX = Path("/agent-environment")
RUN = Path.cwd()
ARTIFACTS = Path("/logs/artifacts")
PARITY_TASK = SANDBOX / "atlas-parity-task.json"
# Uploaded by the Harbor agent when GITHUB_TOKEN is set on the host; removed as soon as it is read.
GITHUB_TOKEN_FILE = RUN / "github-token"
# Exit code for model/API failures, so the Harbor agent can report them as infrastructure errors.
API_ERROR_EXIT = 3
# Running out of turns or tool calls is an agent outcome and is scored, as in upstream run_eval.py.
BUDGET_REASONS = {"max_turns_reached", "max_tool_calls_reached"}
# Preserve the legacy server prefixes used in the public task allowlists.
SERVER_ALIASES = {"brave": "brave-search", "MongoDB": "mongodb"}


def request(url, token, payload=None, timeout=5):
    headers = {"Authorization": f"Bearer {token}"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    data = json.dumps(payload).encode() if payload is not None else None
    with urllib.request.urlopen(
        urllib.request.Request(url, headers=headers, data=data), timeout=timeout,
    ) as response:
        return json.load(response)


def wait_for(url, token, process):
    for _ in range(90):
        if process.poll() is not None:
            raise RuntimeError(f"Service at {url} exited during startup.")
        try:
            request(url, token)
            return
        except (TimeoutError, URLError):
            time.sleep(1)
    raise RuntimeError(f"Service at {url} failed its readiness check.")


def stop_process(process):
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def save_answer(items, logs):
    """Write the final answer and return the harness errors that are not budget limits."""
    messages = [item["data"] for item in items if item.get("type") == "message"]
    errors = [item.get("data") for item in items if item.get("type") == "error"]
    if errors:
        (logs / "atlas-errors.json").write_text(json.dumps(errors, indent=2) + "\n")
    (logs / "atlas-trajectory.json").write_text(json.dumps(messages) + "\n")
    answer = next(
        (message["content"] for message in reversed(messages)
         if message.get("role") == "assistant" and message.get("content")),
        "",
    )
    (ARTIFACTS / "answer.txt").write_text(answer)
    return [
        error for error in errors
        if not (isinstance(error, dict) and error.get("reason") in BUDGET_REASONS)
    ]


def read_github_token():
    if not GITHUB_TOKEN_FILE.is_file():
        return None
    token = GITHUB_TOKEN_FILE.read_text().strip()
    GITHUB_TOKEN_FILE.unlink()
    return token or None


@contextmanager
def sandbox_connection(servers, logs, github_token=None):
    external_url = os.environ.get("MCP_ATLAS_SANDBOX_URL")
    external_token = os.environ.get("MCP_ATLAS_SANDBOX_TOKEN")
    if external_url or external_token:
        if not external_url or not external_token:
            raise ValueError("Set both MCP_ATLAS_SANDBOX_URL and MCP_ATLAS_SANDBOX_TOKEN.")
        yield external_url.rstrip("/"), external_token
        return
    if "github" in servers and not github_token:
        raise ValueError(
            "GitHub tasks need GITHUB_TOKEN set on the host, or an external sandbox via "
            "MCP_ATLAS_SANDBOX_URL and MCP_ATLAS_SANDBOX_TOKEN."
        )

    sandbox_url = "http://127.0.0.1:1984"
    sandbox_token = secrets.token_urlsafe(24)
    sandbox_env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG") if key in os.environ}
    sandbox_env.update(ENABLED_SERVERS=",".join(sorted(servers)), SANDBOX_AUTH_TOKEN=sandbox_token)
    if "github" in servers:
        sandbox_env["GITHUB_TOKEN"] = github_token
    with (logs / "atlas-sandbox.log").open("w") as log, subprocess.Popen(
        [str(SANDBOX / "entrypoint.sh"), str(SANDBOX / ".venv/bin/python"),
         "-m", "uvicorn", "agent_environment.main:app", "--host", "127.0.0.1", "--port", "1984"],
        cwd=SANDBOX, env=sandbox_env, stdout=log, stderr=subprocess.STDOUT,
    ) as sandbox:
        try:
            wait_for(f"{sandbox_url}/enabled-servers", sandbox_token, sandbox)
            yield sandbox_url, sandbox_token
        finally:
            stop_process(sandbox)


def main():
    if not PARITY_TASK.is_file():
        raise FileNotFoundError(
            f"{PARITY_TASK} is missing. Generate parity tasks with --split parity to run the upstream agent."
        )
    task = json.loads(PARITY_TASK.read_text())
    prefixes = {tool.split("_", 1)[0] for tool in task["tools"]}
    servers = {SERVER_ALIASES.get(prefix, prefix) for prefix in prefixes}
    harness_url = "http://127.0.0.1:3001"
    harness_token = secrets.token_urlsafe(24)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    logs = Path("/logs/agent")
    logs.mkdir(exist_ok=True)
    harness_env = {
        key: os.environ[key] for key in ("HOME", "PATH", "LLM_BASE_URL", "LLM_API_KEY")
        if key in os.environ
    }
    github_token = read_github_token()
    with sandbox_connection(servers, logs, github_token) as (sandbox_url, sandbox_token):
        harness_env.update(
            MCP_SANDBOX_URL=sandbox_url, SANDBOX_AUTH_TOKEN=sandbox_token,
            HARNESS_AUTH_TOKEN=harness_token,
        )
        with (logs / "atlas-harness.log").open("w") as log, subprocess.Popen(
            ["node", "dist/index.js"], cwd=RUN, env=harness_env, stdout=log, stderr=subprocess.STDOUT,
        ) as harness:
            try:
                wait_for(f"{harness_url}/health", harness_token, harness)
                try:
                    items = request(
                        f"{harness_url}/v2/mcp_eval/run_agent", harness_token,
                        {
                            "task_id": task["task_id"],
                            "model": os.environ["ATLAS_MODEL"],
                            "messages": [{"role": "user", "content": task["prompt"]}],
                            "enabledTools": task["tools"],
                            "image": "ghcr.io/scaleapi/mcp-atlas:1.2.8",
                            "tags": {"task_id": task["task_id"]},
                            "max_turns": 256,
                            "max_tool_calls": 100,
                            "extra_llm_params": {"temperature": 0, "max_tokens": 4096},
                        },
                        timeout=1800,
                    )
                except (URLError, TimeoutError) as exc:
                    print(f"The upstream harness request failed: {exc}", file=sys.stderr)
                    sys.exit(API_ERROR_EXIT)
                api_errors = save_answer(items, logs)
                if api_errors:
                    print(f"The upstream harness reported {len(api_errors)} model or API error(s); "
                          "see atlas-errors.json.", file=sys.stderr)
                    sys.exit(API_ERROR_EXIT)
            finally:
                stop_process(harness)


if __name__ == "__main__":
    main()
