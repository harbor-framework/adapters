"""Reuse scoring functions of the upstream runner without its Docker code.

``tools/run_benchmark.py`` measures workspace mutations and applies the bounded
semantic fallback. Importing it would also need the whole orchestration stack,
so the required functions are copied verbatim from the pinned file when tasks
are generated. Nothing is reimplemented here.
"""

from __future__ import annotations

import ast
from pathlib import Path

RUNNER_FUNCTIONS = (
    "safe_chmod",
    "make_readable",
    "aggregate_workspace_mutations",
    "measure_agent_workspace_mutation",
    "grader_contract_error",
    "attach_semantic_judge",
)

_HEADER = '''"""Functions copied verbatim from Harness-Bench tools/run_benchmark.py.

Source: https://github.com/Qihoo360/harness-bench/blob/{commit}/tools/run_benchmark.py
License: Apache-2.0
"""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from harnessbench.grading.oracle_contract import (
    WORKSPACE_MUTATION_SCHEMA_VERSION,
    normalize_mutation_contract,
    workspace_mutation_report,
)
from harnessbench.grading.outcome_cases import aggregate_case_checks
from harnessbench.grading.semantic_judge import (
    run_semantic_judge,
    validate_judge_config,
)
'''


def extract_runner_functions(runner: Path, commit: str) -> str:
    source = runner.read_text(encoding="utf-8")
    found = {
        node.name: ast.get_source_segment(source, node)
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
    }
    segments = [found.get(name) for name in RUNNER_FUNCTIONS]
    missing = [
        name for name, text in zip(RUNNER_FUNCTIONS, segments, strict=True) if not text
    ]
    if missing:
        raise RuntimeError(f"upstream runner functions are missing: {missing}")
    body = "\n\n\n".join(text for text in segments if text)
    return _HEADER.replace("{commit}", commit) + "\n\n" + body + "\n"
