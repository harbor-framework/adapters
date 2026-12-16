"""Run the upstream TypeScript agent in a Harbor parity trial."""

import os
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent

from .invoke_atlas import API_ERROR_EXIT

REMOTE = "/tmp/atlas-parity"


class ApiError(RuntimeError):
    """A model or API failure in the upstream harness.

    Harbor classifies trial errors by exception class name. ``ApiError`` is retried and
    left unscored, so a provider outage is not recorded as a zero.
    """


class AtlasAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "atlas-upstream"

    def version(self) -> str:
        return os.environ["ATLAS_UPSTREAM_REVISION"]

    async def setup(self, environment):
        archive = Path(os.environ["ATLAS_HARNESS_ARCHIVE"])
        if not archive.is_file():
            raise FileNotFoundError(f"Atlas harness archive does not exist: {archive}")
        result = await environment.exec(f"mkdir -p {REMOTE}")
        if result.return_code != 0:
            raise RuntimeError(result.stderr)
        await environment.upload_file(archive, f"{REMOTE}/harness.tar.gz")
        await environment.upload_file(
            Path(__file__).with_name("invoke_atlas.py"), f"{REMOTE}/invoke_atlas.py",
        )
        result = await environment.exec(f"tar -xzf {REMOTE}/harness.tar.gz -C {REMOTE}")
        if result.return_code != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"Could not extract the Atlas harness archive (exit {result.return_code}). {detail}")

    async def run(self, instruction, environment, context):
        env = {
            "LLM_BASE_URL": os.environ["ATLAS_AGENT_BASE_URL"],
            "LLM_API_KEY": os.environ["ATLAS_AGENT_API_KEY"],
            "ATLAS_MODEL": str(self.model_name),
        }
        for key in ("MCP_ATLAS_SANDBOX_URL", "MCP_ATLAS_SANDBOX_TOKEN"):
            if key in os.environ:
                env[key] = os.environ[key]
        if os.environ.get("GITHUB_TOKEN"):
            # GitHub tasks run the in-container sandbox with this token. invoke_atlas.py deletes the
            # file on startup; it is never written to logs or passed to the agent model.
            with tempfile.NamedTemporaryFile("w") as credential:
                credential.write(os.environ["GITHUB_TOKEN"])
                credential.flush()
                await environment.upload_file(credential.name, f"{REMOTE}/github-token")
        result = await environment.exec(f"cd {REMOTE} && python3 invoke_atlas.py", env=env)
        (self.logs_dir / "upstream-harness-output.log").write_text(
            (result.stdout or "") + (result.stderr or ""),
        )
        if result.return_code == API_ERROR_EXIT:
            raise ApiError("The upstream Atlas harness hit a model or API error. See upstream-harness-output.log.")
        if result.return_code != 0:
            raise RuntimeError("The upstream Atlas harness failed. See upstream-harness-output.log.")
        await environment.download_file("/logs/artifacts/answer.txt", self.logs_dir / "answer.txt")
