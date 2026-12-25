"""Reject a Docker offline task if the runtime attached a network."""

from pathlib import Path


def require_offline():
    # Docker Desktop can expose inactive tunl0/ip6tnl0 even with network_mode: none.
    # The kernel's IFF_UP bit distinguishes these from a usable interface.
    for interface in Path("/sys/class/net").iterdir():
        if interface.name != "lo" and int((interface / "flags").read_text(), 16) & 1:
            raise RuntimeError(
                f"docker-offline requires network_mode: none, found {interface.name}"
            )


if __name__ == "__main__":
    require_offline()
