"""Real-container controls for submission admission and phase network policies."""

import argparse
import asyncio
import json
import shlex
import shutil
from pathlib import Path

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from verify_separate import SavedSubmissionAgent, run_trial, save

from supergpqa.adapter import DATA_URL

PROVIDER_URL = "https://app.ppapi.ai/v1/models"
PROBE_CODE = """import json, urllib.request, urllib.error
results = {}
for name, url in URLS.items():
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            results[name] = {"status": response.status, "bytes": len(response.read(32))}
    except urllib.error.HTTPError as exc:
        results[name] = {"http_error": exc.code}
    except (urllib.error.URLError, TimeoutError) as exc:
        results[name] = {"network_error": type(exc).__name__, "error": str(exc)}
print(json.dumps(results))
"""


class NetworkProbeAgent(SavedSubmissionAgent):
    def __init__(self, *args, provider_allowed: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider_allowed = provider_allowed

    async def probe(self, environment: BaseEnvironment, urls: dict) -> dict:
        code = "URLS = " + repr(urls) + "\n" + PROBE_CODE
        result = await environment.exec("python3 -c " + shlex.quote(code))
        if result.return_code:
            raise RuntimeError(result.stderr)
        return json.loads(result.stdout or "")

    async def setup(self, environment: BaseEnvironment) -> None:
        self.before = await self.probe(environment, {"source": DATA_URL})
        save(self.logs_dir / "network-setup.json", self.before)
        assert self.before["source"].get("status") == 200, self.before

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        results = await self.probe(
            environment, {"source": DATA_URL, "provider": PROVIDER_URL}
        )
        save(
            self.logs_dir / "network-probe.json",
            {
                "setup": self.before,
                "agent": results,
                "provider_allowed_by_trial": self.provider_allowed,
                "credentials_used": False,
            },
        )
        assert (
            "network_error" in results["source"]
            or results["source"].get("http_error") == 403
        )
        if self.provider_allowed:
            assert (
                results["provider"].get("status") == 200
                or results["provider"].get("http_error") == 401
            )
        else:
            assert (
                "network_error" in results["provider"]
                or results["provider"].get("http_error") == 403
            )
        await super().run(instruction, environment, context)


class MalformedSubmissionAgent(SavedSubmissionAgent):
    def __init__(self, *args, mode: str = "file", **kwargs):
        super().__init__(*args, **kwargs)
        self.mode = mode

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        commands = {
            "directory": "mkdir /app/answer.txt",
            "fifo": "mkfifo /app/answer.txt",
            "broken-symlink": "ln -s /app/nonexistent /app/answer.txt",
        }
        if self.mode in commands:
            result = await environment.exec(commands[self.mode])
            assert result.return_code == 0, result.stderr
        elif self.mode == "symlink":
            await environment.upload_file(
                source_path=self.submission_path, target_path="/app/target.txt"
            )
            result = await environment.exec("ln -s /app/target.txt /app/answer.txt")
            assert result.return_code == 0, result.stderr
        elif self.mode != "missing":
            await super().run(instruction, environment, context)
            if self.mode == "chmod-000":
                result = await environment.exec("chmod 000 /app/answer.txt")
                assert result.return_code == 0, result.stderr


def verifier_diagnostic(task: Path, target: Path) -> Path:
    if not target.exists():
        shutil.copytree(task, target)
        code = (
            "URLS = "
            + repr({"source": DATA_URL, "provider": PROVIDER_URL})
            + "\n"
            + PROBE_CODE
        )
        code += '\nfrom pathlib import Path\nPath("/logs/verifier/network-probe.json").write_text(json.dumps(results, indent=2))\nassert all("network_error" in r for r in results.values()), results\n'
        (target / "tests/network_probe.py").write_text(code)
        script = target / "tests/test.sh"
        script.write_text(
            script.read_text().replace(
                "set -euo pipefail\n",
                "set -euo pipefail\npython3 /tests/network_probe.py\n",
            )
        )
    return target


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    task, out = args.task.resolve(), args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    row = json.loads((task / "tests/record.json").read_text())
    correct = out / "correct.txt"
    correct.write_text("Answer: " + row["answer_letter"] + "\n")
    invalid = out / "invalid-utf8.txt"
    invalid.write_bytes(b"\xff")
    oversized = out / "oversized.txt"
    with oversized.open("wb") as stream:
        stream.write(correct.read_bytes())
        stream.seek(1024 * 1024)
        stream.write(b"x")
    cases = [
        ("network-default", correct, "network", 1),
        ("network-provider-override", correct, "network-override", 1),
        ("invalid-utf8", invalid, "file", 0),
        ("oversized", oversized, "file", 0),
        ("directory", correct, "directory", 0),
        ("fifo", correct, "fifo", 0),
        ("symlink", correct, "symlink", 0),
        ("broken-symlink", correct, "broken-symlink", 0),
        ("chmod-000", correct, "chmod-000", 0),
        ("missing", correct, "missing", 0),
    ]
    results = {}
    for name, submission, mode, expected in cases:
        kwargs = {"submission_path": str(submission)}
        agent = {
            "import_path": "verify_review_fixes:MalformedSubmissionAgent",
            "kwargs": kwargs,
        }
        if mode.startswith("network"):
            agent["import_path"] = "verify_review_fixes:NetworkProbeAgent"
            kwargs["provider_allowed"] = mode == "network-override"
            if mode == "network-override":
                agent["extra_allowed_hosts"] = ["app.ppapi.ai"]
        else:
            kwargs["mode"] = mode
        result = await run_trial(task, out / name, agent=agent)
        assert result["reward"] == expected, (name, result)
        manifest = json.loads((out / name / "artifacts/manifest.json").read_text())
        result["answer_artifact"] = [
            e for e in manifest if e["source"] == "/app/answer.txt"
        ]
        result["grader_status"] = json.loads(
            (out / name / "verifier/result.json").read_text()
        )["status"]
        results[name] = result
        save(
            out / "controls.json",
            {"task_name": "m-a-p/" + task.name, "model_calls": 0, "results": results},
        )
        print(name, result, flush=True)
    diagnostic = verifier_diagnostic(task, out / "verifier-network-task")
    result = await run_trial(
        diagnostic, out / "verifier-network", agent={"name": "oracle"}
    )
    assert result["reward"] == 1, result
    results["verifier-network-diagnostic"] = result
    save(
        out / "controls.json",
        {
            "task_name": "m-a-p/" + task.name,
            "model_calls": 0,
            "results": results,
            "diagnostic_variant": "Adds only a trusted verifier network probe before the normal grader",
        },
    )
    print("verifier-network-diagnostic", result, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
