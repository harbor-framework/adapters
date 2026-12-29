"""Exercise the Codex tools from inside the AddTwo agent image, without a model."""

import asyncio
import os
import tomllib
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    config = tomllib.loads(Path("/tmp/codex.toml").read_text())
    server = config["mcp_servers"]["tlaps_check"]
    params = StdioServerParameters(
        command=server["command"],
        args=server["args"],
        env={key: os.environ[key] for key in server["env_vars"] if key in os.environ},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as session:
        await session.initialize()
        assert {t.name for t in (await session.list_tools()).tools} == {
            "check_proof",
            "run_tlapm",
        }
        args = [
            "--strict",
            "--toolbox",
            "8",
            "17",
            "-I",
            os.environ["TLAPS_LIB"],
            "-I",
            os.environ["COMMUNITY_LIB"],
            "AddTwo.tla",
        ]
        for name, inputs, expected in [
            (
                "check_proof",
                {"file": "AddTwo.tla", "sany_only": True},
                "SANY-STATUS: valid",
            ),
            ("run_tlapm", {"args": args}, "obligations proved"),
            (
                "check_proof",
                {"file": "AddTwo.tla", "check_session": "proof-session"},
                "PASS — 2/2",
            ),
        ]:
            result = await session.call_tool(name, inputs)
            text = result.content[0].text
            assert not result.isError and expected in text, text[-1500:]


if __name__ == "__main__":
    asyncio.run(main())
