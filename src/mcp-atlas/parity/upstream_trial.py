"""Original side of the MCP Atlas parity experiment: one task, upstream runner, fresh sandbox.

Starts a fresh sandbox container (``ATLAS_SANDBOX_IMAGE``: the upstream image with its tool
servers made to start, as built by run_parity.sh) and the
upstream TypeScript agent harness, then calls upstream ``run_eval.run_one_task`` with the
same settings the Harbor side uses. The task comes from the generated parity task's
``environment/atlas-parity-task.json``, so both sides read the identical prompt and tool list.

Environment: ATLAS_MODEL, ATLAS_AGENT_BASE_URL, ATLAS_AGENT_API_KEY, and GITHUB_TOKEN for
GitHub-backed tasks.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen

import aiohttp

from mcp_atlas.invoke_atlas import SERVER_ALIASES

# run_parity.sh sets this to the "sandbox" stage of the task environment Dockerfile, which the
# Harbor tasks also build on: the upstream image with its tool servers made to start again.
IMAGE = os.environ.get("ATLAS_SANDBOX_IMAGE", "ghcr.io/scaleapi/mcp-atlas:1.2.8")
SANDBOX_PORT = 18115
HARNESS_PORT = 18116


def wait_ready(url, harness):
    for _ in range(180):
        if harness.poll() is not None:
            raise RuntimeError("Upstream harness exited. See the task harness log.")
        try:
            with urlopen(url, timeout=3):
                return
        except OSError:
            time.sleep(1)
    raise RuntimeError(f"Service did not become ready at {url}.")


async def call_original_runner(upstream, task, model):
    spec = importlib.util.spec_from_file_location("atlas_run_eval", upstream / "run_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    settings = argparse.Namespace(
        model=model, image=IMAGE, max_turns=256, max_tool_calls=100, tool_output_cap=None,
        context_window_management=None, system_prompt=None, timeout=1800,
        extra_llm_params={"temperature": 0, "max_tokens": 4096},
    )
    async with aiohttp.ClientSession() as session:
        return await module.run_one_task(
            session, {"TASK": task["task_id"], "PROMPT": task["prompt"], "ENABLED_TOOLS": task["tools"]},
            settings, asyncio.Semaphore(1),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", type=Path, required=True,
                        help="scaleapi/mcp-atlas checkout with services/agent-harness built")
    parser.add_argument("--task", type=Path, required=True, help="Generated atlas-parity-task.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    task = json.loads(args.task.read_text())
    servers = {SERVER_ALIASES.get(prefix, prefix) for prefix in (tool.split("_", 1)[0] for tool in task["tools"])}
    if "github" in servers and not os.environ.get("GITHUB_TOKEN"):
        raise SystemExit(f"Task {task['task_id']} uses GitHub tools; set GITHUB_TOKEN.")
    args.output.parent.mkdir(parents=True, exist_ok=True)

    # run_eval.py reads these when it is imported.
    os.environ["HARNESS_URL"] = f"http://127.0.0.1:{HARNESS_PORT}"
    os.environ["MCP_SANDBOX_URL"] = f"http://127.0.0.1:{SANDBOX_PORT}"
    os.environ["SANDBOX_AUTH_TOKEN"] = secrets.token_urlsafe(24)
    os.environ["HARNESS_AUTH_TOKEN"] = secrets.token_urlsafe(24)
    os.environ["ENABLED_SERVERS"] = ",".join(sorted(servers))
    harness_env = {
        **{key: value for key, value in os.environ.items() if key != "GITHUB_TOKEN"},
        "PORT": str(HARNESS_PORT), "HOST": "127.0.0.1",
        "LLM_BASE_URL": os.environ["ATLAS_AGENT_BASE_URL"],
        "LLM_API_KEY": os.environ["ATLAS_AGENT_API_KEY"],
    }
    secret_args = ["--env", "GITHUB_TOKEN"] if "github" in servers else []
    container = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", f"127.0.0.1:{SANDBOX_PORT}:1984",
         "--env", "SANDBOX_AUTH_TOKEN", "--env", "ENABLED_SERVERS", *secret_args, IMAGE],
        text=True,
    ).strip()
    try:
        with args.output.with_suffix(".harness.log").open("w") as log, subprocess.Popen(
            ["node", "dist/index.js"], cwd=args.upstream_dir / "services/agent-harness",
            env=harness_env, stdout=log, stderr=subprocess.STDOUT,
        ) as harness:
            try:
                wait_ready(os.environ["MCP_SANDBOX_URL"] + "/health", harness)
                wait_ready(os.environ["HARNESS_URL"] + "/health", harness)
                result = asyncio.run(call_original_runner(args.upstream_dir, task, os.environ["ATLAS_MODEL"]))
                args.output.write_text(json.dumps(result) + "\n")
                if not result["raw_conversation_history"]:
                    raise RuntimeError(f"Original harness failed. See {args.output}.")
            finally:
                if harness.poll() is None:
                    harness.terminate()
    finally:
        with args.output.with_suffix(".sandbox.log").open("w") as log:
            subprocess.run(["docker", "logs", container], stdout=log, stderr=subprocess.STDOUT)
        subprocess.run(["docker", "rm", "-f", container], capture_output=True)


if __name__ == "__main__":
    main()
