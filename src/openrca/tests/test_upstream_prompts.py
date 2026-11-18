from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from openrca import openrca_parity_runner as runner
from openrca.upstream_prompts import (
    agent_prompt,
    basic_prompt_Bank,
    basic_prompt_Market,
    basic_prompt_Telecom,
)


@pytest.mark.parametrize(
    ("system", "upstream"),
    [
        ("Bank", basic_prompt_Bank),
        ("Telecom", basic_prompt_Telecom),
        ("Market/cloudbed-1", basic_prompt_Market),
        ("Market/cloudbed-2", basic_prompt_Market),
    ],
)
def test_selects_upstream_schema_and_candidates(system: str, upstream) -> None:
    markdown = f"## System\n{system} (description)\n\n## Task\nDiagnose.\n"
    background, candidates = runner._system_prompts(markdown)
    assert background == upstream.schema
    assert candidates == upstream.cand
    assert upstream.schema in runner._build_controller_system("Diagnose.", background)
    assert runner.CONTROLLER_RULES == agent_prompt.rules


def test_vendored_prompt_files_match_pinned_revision() -> None:
    expected = {
        "agent_prompt.py": "d55205527ec9ed7ca03e5c7fd096483479b41ecc085932b2e7631506584c4c4a",
        "basic_prompt_Bank.py": "a702127cd22cde022f7f3975c0ab3203c15d8ceb0e74b3357f2615d1fafef987",
        "basic_prompt_Market.py": "d54e2f710290019446c3b9a6d4636f0c2140aba14096c081ff7d2ca1d82fb23e",
        "basic_prompt_Telecom.py": "f0fcdbc4ec481fb17b660d7e6b765cfaee78366f3d2834056bc980e18f3e414d",
    }
    directory = Path(agent_prompt.__file__).parent
    for name, digest in expected.items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
