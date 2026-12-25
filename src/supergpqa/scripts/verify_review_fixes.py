"""Offline answer-boundary controls and real agent-phase network checks."""

import argparse
import asyncio
import json
import shlex
from pathlib import Path

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from verify_separate import SavedSubmissionAgent, run_trial, save

from supergpqa.adapter import DATA_URL


class NetworkProbeAgent(SavedSubmissionAgent):
    """Check the same public source before and during agent execution."""

    async def probe(self, environment: BaseEnvironment, url: str) -> dict:
        code = """import json, urllib.request, urllib.error
try:
    with urllib.request.urlopen(URL, timeout=15) as r:
        print(json.dumps({"status": r.status, "bytes": len(r.read(32))}))
except urllib.error.HTTPError as e:
    print(json.dumps({"http_error": e.code, "error": str(e)}))
except (urllib.error.URLError, TimeoutError) as e:
    print(json.dumps({"network_error": type(e).__name__, "error": str(e)}))
""".replace("URL,", repr(url) + ",")
        result = await environment.exec("python3 -c " + shlex.quote(code))
        if result.return_code:
            raise RuntimeError(result.stderr)
        return json.loads(result.stdout or "")

    async def setup(self, environment: BaseEnvironment) -> None:
        self.before = await self.probe(environment, DATA_URL)
        save(self.logs_dir / "network-setup.json", self.before)
        assert self.before.get("status") == 200, self.before

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        blocked = await self.probe(environment, DATA_URL)
        provider = await self.probe(environment, "https://app.ppapi.ai/v1/models")
        evidence = {
            "setup_public_source": self.before,
            "agent_public_source": blocked,
            "agent_allowed_provider": provider,
            "credentials_used": False,
        }
        save(self.logs_dir / "network-probe.json", evidence)
        assert "network_error" in blocked or blocked.get("http_error") == 403, evidence
        assert provider.get("status") == 200 or provider.get("http_error") in (
            401,
            403,
        ), evidence
        await super().run(instruction, environment, context)


class MalformedSubmissionAgent(SavedSubmissionAgent):
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if self.submission_path.name == "directory":
            result = await environment.exec("mkdir -p /app/answer.txt")
            assert result.return_code == 0, result.stderr
        elif self.submission_path.name != "missing":
            await super().run(instruction, environment, context)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    row = json.loads((args.task / "tests/record.json").read_text())
    correct = out / "correct.txt"
    correct.write_text("Answer: " + row["answer_letter"] + "\n")
    invalid = out / "invalid-utf8.txt"
    invalid.write_bytes(b"\xff")
    results = {}
    for name, submission in [
        ("network", correct),
        ("invalid-utf8", invalid),
        ("directory", out / "directory"),
        ("missing", out / "missing"),
    ]:
        result = await run_trial(
            args.task,
            out / name,
            agent={
                "import_path": "verify_review_fixes:"
                + (
                    "NetworkProbeAgent"
                    if name == "network"
                    else "MalformedSubmissionAgent"
                ),
                "kwargs": {"submission_path": str(submission)},
            },
        )
        assert result["reward"] == (1 if name == "network" else 0), result
        results[name] = result
        save(
            out / "controls.json",
            {
                "task_name": "m-a-p/" + args.task.name,
                "model_calls": 0,
                "results": results,
            },
        )
        print(name, result, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
