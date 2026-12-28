"""Claude Code inside upstream's agent wrapper, for parity runs.

Upstream's agents/common.sh runs the CLI under `timeout` with the remaining budget and then calls
it again with `--continue` and a "continue" prompt until the budget ends. When a run fails,
src/run_task.sh starts the wrapper again, for at most three runs in total. A restarted wrapper
resumes the session and, if that fails, starts a fresh session with the task prompt.

Harbor's stock agent runs the CLI once and does not stop it at the task's deadline, so stock runs
and upstream runs use the budget differently. This class repeats upstream's sequence.
"""

import asyncio
import shlex
import time
from typing import Any, override

from harbor.agents.installed.base import NonZeroAgentExitCodeError
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

MAX_RUNS = 3
MIN_RESTART_SECONDS = 60
RESTART_DELAY_SECONDS = 5
# Exit statuses of one CLI invocation, as upstream's run_phase returns them.
FINISHED, TIMED_OUT, FAILED = 0, 124, 1
TIMEOUT = "timeout --signal=TERM --kill-after=30s"


class _DeadlineReached(NonZeroAgentExitCodeError):
    """`timeout` stopped a command of the current phase at the deadline."""


def starts_the_cli(command: str, env: dict[str, str] | None) -> bool:
    """Whether this command of a phase is the CLI run that carries the prompt.

    Harbor put the prompt in an environment variable of the CLI's command up to 0.27 and uploads
    it to a file that the CLI reads on standard input from 0.28 on (harbor#3019), so the command
    itself is what both releases have in common.
    """
    if any(key.startswith("CLAUDE_CODE_INSTRUCTION") for key in env or {}):
        return True
    return "claude --verbose" in command


def continue_prompt(seconds_left: int) -> str:
    """Return the prompt from upstream's agents/common.sh."""
    return (
        "Continue where you left off and complete the task. You have approximately "
        f"{seconds_left // 60} minutes ({seconds_left} seconds) of wall-clock time remaining. "
        "Make sure you utilize this time fully to achieve the best results you can. "
        "Do not ask for user feedback."
    )


class ClaudeCodeUntilDeadline(ClaudeCode):
    """Claude Code with upstream's deadline, continuation loop, and restarts."""

    _deadline = 0.0
    _in_phase = False
    _phases = 0
    _error: NonZeroAgentExitCodeError | None = None

    def _seconds_left(self) -> int:
        return max(0, int(self._deadline - time.monotonic()))

    async def _budget(self, environment: BaseEnvironment) -> int:
        """Read what is left of the budget that the task's healthcheck started."""
        result = await self.exec_as_agent(
            environment,
            command=(
                "echo $(( $(cat /timer_start) + "
                "$(awk -v h=\"$NUM_HOURS\" 'BEGIN{printf \"%d\", h*3600}') - $(date +%s) ))"
            ),
        )
        lines = (result.stdout or "").split()
        if not lines or not lines[-1].lstrip("-").isdigit() or int(lines[-1]) <= 0:
            raise RuntimeError(
                "cannot read the task's remaining budget from /timer_start and NUM_HOURS: "
                f"{result.stdout!r}"
            )
        return int(lines[-1])

    @override
    def _classify_exec_error(self, command: str, result: Any) -> NonZeroAgentExitCodeError:
        # The container's whole-second timeout can expire before the host's deadline.
        # Like run_agent_until_deadline, only accept 124. A SIGKILL (137) can be OOM.
        if self._in_phase and command.startswith(f"{TIMEOUT} ") and result.return_code == TIMED_OUT:
            return _DeadlineReached()
        return super()._classify_exec_error(command, result)

    @override
    async def exec_as_agent(
        self,
        environment: BaseEnvironment,
        command: str,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
        timeout_sec: int | None = None,
    ) -> Any:
        """Stop a phase's commands at the deadline, as upstream's `timeout` does."""
        if not self._in_phase:
            return await super().exec_as_agent(
                environment, command, env=env, cwd=cwd, timeout_sec=timeout_sec
            )
        left = self._seconds_left()
        if left <= 0:
            # The deadline passed while the phase was being set up. The command that carries
            # the prompt is the CLI itself, which must not start now; the rest is cleanup.
            if starts_the_cli(command, env):
                raise _DeadlineReached
            return await super().exec_as_agent(
                environment, command, env=env, cwd=cwd, timeout_sec=timeout_sec
            )
        bounded = f"{TIMEOUT} {left}s bash -o pipefail -c {shlex.quote(command)}"
        try:
            return await super().exec_as_agent(
                environment, bounded, env=env, cwd=cwd, timeout_sec=timeout_sec
            )
        finally:
            if starts_the_cli(command, env):
                # Archive only actual CLI launches. Harbor reads the last phase's own
                # claude-code.txt for cost accounting, even if a continuation wrote nothing.
                transcript = shlex.quote((self.environment_logs_dir / "claude-code.txt").as_posix())
                kept = shlex.quote((self.environment_logs_dir / f"claude-code.{self._phases}.txt").as_posix())
                self._phases += 1
                try:
                    await super().exec_as_agent(
                        environment,
                        command=f"if test -f {transcript}; then cp -f {transcript} {kept}; fi",
                    )
                except Exception as error:  # noqa: BLE001 - archiving must preserve the CLI outcome
                    # Provider errors can include sensitive request details.
                    self.logger.warning("Could not archive %s (%s)", kept, type(error).__name__)

    async def _phase(
        self, prompt: str, resume: bool, environment: BaseEnvironment, context: AgentContext
    ) -> int:
        """Invoke the CLI once (run_phase in agents/common.sh)."""
        if self._seconds_left() <= 0:
            return TIMED_OUT
        self._resume = resume
        self._in_phase = True
        try:
            await super().run(prompt, environment, context)
            status = FINISHED
        except _DeadlineReached:
            status = TIMED_OUT
        except NonZeroAgentExitCodeError as error:
            self._error = error
            status = FAILED
        finally:
            self._resume = False
            self._in_phase = False
        return status

    async def _wrapper(
        self, run_index: int, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> int:
        """Run upstream's wrapper once (run_agent in agents/common.sh)."""
        if run_index > 1:
            status = await self._phase(
                continue_prompt(self._seconds_left()), True, environment, context
            )
            if status == FAILED:
                status = await self._phase(instruction, False, environment, context)
        else:
            status = await self._phase(instruction, False, environment, context)
        while status == FINISHED and self._seconds_left() > 0:
            status = await self._phase(
                continue_prompt(self._seconds_left()), True, environment, context
            )
            await asyncio.sleep(1)  # agents/common.sh pauses after each --continue.
        return status

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        """Run the wrapper until the deadline (run_agent_until_deadline in src/run_task.sh)."""
        self._deadline = time.monotonic() + await self._budget(environment)
        for run_index in range(1, MAX_RUNS + 1):
            status = await self._wrapper(run_index, instruction, environment, context)
            if status != FAILED:
                return
            if run_index == MAX_RUNS or self._seconds_left() < MIN_RESTART_SECONDS:
                break
            await asyncio.sleep(RESTART_DELAY_SECONDS)
        assert self._error is not None
        raise self._error
