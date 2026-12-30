"""Claude Code agent with the SEC-bench Pro Bash sandbox policy.

The official SEC-bench Pro harness runs Claude Code with its Bash tool inside
Claude's own bubblewrap sandbox, network denied and provider credentials
excluded (``harness/configs/claude/*/config.example.toml``). Harbor's built-in
``claude-code`` agent accepts a native Claude settings object through the
``config=`` constructor argument; this adapter ships a thin subclass that
merges that policy into ``config`` and installs the sandbox dependencies
(``bwrap`` / ``socat``).

Network isolation has two independent layers inside the container:

* The Bash tool runs under Claude Code's bubblewrap sandbox with
  ``sandbox.network.deniedDomains = ["*"]`` and
  ``allowUnsandboxedCommands = false``; ``--tools`` also excludes WebFetch and
  WebSearch from the exposed tool surface.
* ``task.toml`` keeps ``network_mode = "public"`` because the agent runtime
  needs network access to reach the model API. The sandbox policy above denies
  network only to Bash commands, matching the official benchmark setup.

The generated tasks also ship the rendered upstream ``AGENTS_<project>.j2`` as
``{work_dir}/CLAUDE.md``. With ``bare: true`` this class appends
``--append-system-prompt-file {work_dir}/CLAUDE.md``, mirroring upstream
``eval_claude.py``'s ``--bare`` mode.

Usage::

    harbor run -p datasets/secbenchpro \
        -a secbenchpro.agent:SecbenchProClaudeCode

The policy cannot be weakened by a caller: if ``config`` is supplied, the
SEC-bench Pro sandbox keys take precedence over it.
"""

from __future__ import annotations

import copy
import json
import shlex
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

from harbor.agents.installed.claude_code import ClaudeCode, ClaudeCodeOptions
from harbor.agents.options import Cli
from pydantic import Field

# Mirrors harness/configs/claude/{v8,sm,linux}/config.example.toml. All three
# projects use the same sandbox block.
SANDBOX_SETTINGS: dict[str, Any] = {
    "disableClaudeAiConnectors": True,
    "disableRemoteControl": True,
    "disableArtifact": True,
    "disableSkillShellExecution": True,
    "disableAllHooks": True,
    "permissions": {"disableBypassPermissionsMode": "disable"},
    "sandbox": {
        "enabled": True,
        "failIfUnavailable": True,
        "autoAllowBashIfSandboxed": True,
        "allowUnsandboxedCommands": False,
        "enableWeakerNestedSandbox": True,
        "network": {"deniedDomains": ["*"]},
        "credentials": {
            "files": [
                {"path": "/root/.claude", "mode": "deny"},
                {"path": "/root/.claude.json", "mode": "deny"},
            ],
            "envVars": [
                {"name": name, "mode": "deny"}
                for name in (
                    "CLAUDE_CODE_USE_BEDROCK",
                    "CLAUDE_CODE_USE_VERTEX",
                    "CLAUDE_CODE_USE_FOUNDRY",
                    "ANTHROPIC_AUTH_TOKEN",
                    "ANTHROPIC_API_KEY",
                    "CLAUDE_CODE_OAUTH_TOKEN",
                )
            ],
        },
    },
}

# Claude's Linux sandbox shells out to bwrap and socat. The official harness
# installs them on demand; images that already ship them are left untouched.
INSTALL_SANDBOX_COMMAND = r"""
set -eu
if ! command -v bwrap >/dev/null 2>&1 || ! command -v socat >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
        apt-get update -qq
        apt-get install -y -qq --no-install-recommends bubblewrap socat
    fi
fi
# Claude Code bind-mounts each /etc/passwd home directory (including
# /home/ubuntu on Ubuntu images). In its user namespace a 0700/0750 home is
# owned by an unmapped uid, so grant traversal only, not directory listing.
for home in /home/*; do
    if [ -d "$home" ]; then
        chmod a+x "$home" 2>/dev/null || true
    fi
done
command -v bwrap
command -v socat
""".strip()


# The official harness passes this list as ``--allowedTools`` (the Linux config
# adds the secb MCP wildcard). Combined with the default permission mode there
# is no interactive approval in print mode, so without it Write/Edit and MCP
# tool calls are denied outright.
BUILTIN_TOOLS = (
    "Agent",
    "Bash",
    "Read",
    "Write",
    "Edit",
    "Glob",
    "Grep",
    "TaskCreate",
    "TaskGet",
    "TaskList",
    "TaskUpdate",
)
ALLOWED_TOOLS = ",".join((*BUILTIN_TOOLS, "mcp__secb__*"))


def _as_settings(source: Any) -> dict[str, Any]:
    if source is None:
        return {}
    if isinstance(source, dict):
        return copy.deepcopy(source)
    return json.loads(Path(source).read_text(encoding="utf-8"))


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge *override* into *base*; *override* wins."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


class SecbenchProClaudeCodeOptions(ClaudeCodeOptions):
    """Claude Code options plus upstream's ``--bare`` switch."""

    bare: Annotated[bool, Cli("--bare")] = Field(
        default=False,
        description=(
            "Run in bare mode; read {work_dir}/CLAUDE.md through "
            "--append-system-prompt-file."
        ),
    )


class SecbenchProClaudeCode(ClaudeCode):
    """Claude Code with the benchmark's sandbox policy enforced."""

    options_model = SecbenchProClaudeCodeOptions
    options: SecbenchProClaudeCodeOptions

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # The official sandbox policy forbids bypassPermissions (Harbor's
        # claude-code default), so pin the CLI to the default permission mode.
        kwargs["permission_mode"] = "default"
        kwargs.setdefault("allowed_tools", ALLOWED_TOOLS)
        # Harbor's BaseInstalledAgent takes native settings via ``config=``;
        # config_source is a read-only property derived from it. Merge before
        # super() so the parent validates and uploads the complete settings.
        # The policy is merged last so a caller cannot relax it.
        config = kwargs.pop("config", None)
        kwargs["config"] = _deep_merge(_as_settings(config), SANDBOX_SETTINGS)
        super().__init__(*args, **kwargs)
        self._work_dir: str | None = None

    def _remember_work_dir(self, environment: Any) -> None:
        task_env_config = getattr(environment, "task_env_config", None)
        self._work_dir = getattr(task_env_config, "workdir", None)

    def build_cli_flags(self) -> str:
        # Official eval_claude.py passes the builtin subset as ``--tools`` too,
        # so the CLI exposes only the benchmark's tool surface (no WebSearch,
        # WebFetch, Skill, Cron, ...). Harbor has no option for this flag.
        flags = super().build_cli_flags()
        if self.options.bare:
            if not self._work_dir:
                raise ValueError("--bare requires the environment workdir")
            prompt_file = PurePosixPath(self._work_dir) / "CLAUDE.md"
            flags = (
                f"{flags} --append-system-prompt-file "
                f"{shlex.quote(prompt_file.as_posix())}"
            )
        tools = f"--tools {shlex.quote(','.join(BUILTIN_TOOLS))}"
        return f"{flags} {tools}".strip()

    async def setup(self, environment: Any) -> None:
        self._remember_work_dir(environment)
        await super().setup(environment)
        exec_as_root = getattr(self, "exec_as_root", None)
        if exec_as_root is not None:
            await exec_as_root(environment, command=INSTALL_SANDBOX_COMMAND)
        else:
            await environment.exec(command=INSTALL_SANDBOX_COMMAND, user="root")

    async def run(self, instruction: str, environment: Any, context: Any) -> None:
        self._remember_work_dir(environment)
        await super().run(instruction, environment, context)
