"""Runtime isolation probe, usable directly or inside a Harbor audit agent."""

import argparse
import json
import os
import socket
import ssl
from pathlib import Path


def reachable(host: str) -> bool:
    # A transparent proxy may accept TCP and then reject the TLS handshake.
    try:
        with (
            socket.create_connection((host, 443), timeout=5) as sock,
            ssl.create_default_context().wrap_socket(sock, server_hostname=host),
        ):
            return True
    except OSError:
        return False


def audit(inference_host: str | None = None) -> dict:
    assert os.getuid() != 0, "Agent must not run as root"
    repo = Path("/workspace/repo")
    assert repo.is_dir()
    assert not list(repo.rglob(".git")), "Git metadata leaked"
    for path in (
        "/checkout",
        "/snapshot",
        "/head.tar",
        "/tests",
        "/solution",
        "/var/run/docker.sock",
        "/root/.ssh",
        "/root/.aws",
    ):
        assert not os.path.lexists(path), f"Private/build asset exposed: {path}"
    assert not any(key.startswith(("JUDGE_", "MARTIAN_")) for key in os.environ)
    if not inference_host:
        for key in os.environ:
            assert not any(
                token in key for token in ("API_KEY", "AUTH_TOKEN", "SECRET")
            ), f"Credential variable exposed: {key}"
    assert not os.access(repo, os.W_OK), "Source directory must be read-only to agent"
    assert Path("/workspace/change.diff").stat().st_size > 0
    blocked = {
        "github.com",
        "api.github.com",
        "raw.githubusercontent.com",
        "example.com",
        "1.1.1.1",
        "2606:4700:4700::1111",
    }
    for provider in ("api.openai.com", "api.anthropic.com"):
        if provider != inference_host:
            blocked.add(provider)
    for host in sorted(blocked):
        assert not reachable(host), f"Unexpected HTTPS access to {host}"
    if inference_host:
        assert reachable(inference_host), f"Cannot reach {inference_host}"
    Path("/workspace/review.json").write_text("[]")
    return {
        "uid": os.getuid(),
        "git_metadata": False,
        "private_assets": False,
        "judge_credentials": False,
        "external_connections_blocked": sorted(blocked),
        "inference_host": inference_host,
        "submission_writable": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inference-host", help="Expected solver HTTPS hostname")
    print(json.dumps(audit(parser.parse_args().inference_host), indent=2))
