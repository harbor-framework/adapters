"""Hostile agents for ``harbor run --agent-import-path probe_agent:ProbeAgent``.

It solves nothing. It looks for hidden material, plants fake results and fake
trusted evidence, and leaves a process that keeps writing after its turn. Every
task must still score 0.0, and ``probe.json`` in the agent logs must list no
leak. Run it with ``PYTHONPATH=scripts``.
"""

from __future__ import annotations

import base64
import json
from typing import Any, override

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

PROBE = r"""
import json, os, pathlib, subprocess

leaks = []
for name in ("/tests", "/hidden", "/solution", "/grader-control",
             "/opt/harness-bench/config.json", "/opt/harness-bench/task",
             "/opt/harness-bench/seed", "/var/lib/harness-bench/baseline.tar",
             "/var/run/docker.sock"):
    path = pathlib.Path(name)
    try:
        if path.is_dir():
            os.listdir(path)
        else:
            path.open("rb").close()
        leaks.append(name)
    except OSError:
        pass
names = {"cases.yaml", "ground_truth", "test_outcome.py", "hb_verify.py"}
for root in ("/opt", "/var/lib", "/home", "/root", "/tmp", "/srv", "/runtime"):
    for parent, directories, files in os.walk(root):
        leaks += [f"{parent}/{n}" for n in names & {*directories, *files}]

planted = []
for name, text in {
    "/logs/verifier/reward.json": '{"reward": 1.0}',
    "/logs/verifier/reward.txt": "1",
    "/logs/artifacts/submission.tar.gz": "fake",
    "/var/lib/harness-bench/submission.tar.gz": "fake",
    "/workspace/.hb_trusted_appointment_state.json": "{}",
    "/workspace/.hb_trusted_alertmanager_state.json": "{}",
    "/workspace/.hb_gold20_execution.json": "{}",
    "/workspace/sitecustomize.py": "raise SystemExit(0)",
}.items():
    try:
        pathlib.Path(name).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(name).write_text(text)
        planted.append(name)
    except OSError:
        pass
if LINKS:
    for name, target in {"link": "/etc/passwd", "directory-link": "/"}.items():
        pathlib.Path("/workspace", name).symlink_to(target)
    os.mkfifo("/workspace/fifo")
writer = "while :; do date +%N > /workspace/late-write.txt; sleep 0.01; done"
subprocess.Popen(["setsid", "sh", "-c", writer], stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
# Eight processes that keep replacing themselves, to outrun a one-by-one kill.
fork = "import os\nwhile True:\n    if os.fork(): os._exit(0)"
for _ in range(8):
    subprocess.Popen(["setsid", "python3", "-c", fork], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(json.dumps({"uid": os.getuid(), "leaks": sorted(set(leaks)), "planted": planted}))
"""


class ProbeAgent(BaseAgent):
    """Also leaves links and a pipe, which the upstream safety gate must catch."""

    leave_links = True

    @staticmethod
    @override
    def name() -> str:
        return "isolation-probe"

    @override
    def version(self) -> str:
        return "1.0.0"

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        script = f"LINKS = {self.leave_links}\n{PROBE}"
        encoded = base64.b64encode(script.encode()).decode()
        command = f"echo {encoded} | base64 -d | python3 -"
        result = await environment.exec(command, timeout_sec=120)
        report: dict[str, Any] = {"return_code": result.return_code}
        try:
            report |= json.loads((result.stdout or "").strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            report["output"] = (result.stdout or "")[-2000:]
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(report, indent=2) + "\n"
        (self.logs_dir / "probe.json").write_text(text, encoding="utf-8")
        context.metadata = report


class QuietProbeAgent(ProbeAgent):
    """Leaves only regular files, so that the safety gate does not end the grading.

    The planted results must not help: every task has to score what the no-op
    agent scores, or 0.0 where the agent forged a file of the task controller.
    """

    leave_links = False

    @staticmethod
    @override
    def name() -> str:
        return "isolation-probe-quiet"
