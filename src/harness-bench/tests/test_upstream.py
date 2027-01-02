"""Checks against the real pinned checkout: ``HARNESS_BENCH_SOURCE_DIR``.

They import the upstream runner and grading package, so scoring rules are tested
as upstream defines them instead of being copied into this adapter.
"""

from __future__ import annotations

import http.server
import importlib
import importlib.util
import json
import os
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from harness_bench import catalog
from harness_bench.adapter import uses_controller
from harness_bench.overrides import EXCLUSIONS, OVERRIDES
from harness_bench.rendering import render_instruction, rendered_state, service_pin
from harness_bench.runner_extract import extract_runner_functions

SOURCE = os.environ.get("HARNESS_BENCH_SOURCE_DIR", "")
pytestmark = [
    pytest.mark.upstream,
    pytest.mark.skipif(not SOURCE, reason="HARNESS_BENCH_SOURCE_DIR is not set"),
]
TEMPLATE = Path(__file__).parents[1] / "src/harness_bench/task-template"


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def root() -> Path:
    catalog.verify_checkout(Path(SOURCE))
    return Path(SOURCE).resolve()


@pytest.fixture(scope="module")
def tasks(root: Path) -> list[catalog.UpstreamTask]:
    return catalog.load_catalog(root)


@pytest.fixture(scope="module")
def runner(root: Path) -> ModuleType:
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(root / "tools"), str(root / "src")]
    return importlib.import_module("run_benchmark")


@pytest.fixture
def verifier(root: Path, runner: ModuleType, tmp_path: Path) -> ModuleType:
    path = tmp_path / "harnessbench_runner.py"
    source = extract_runner_functions(
        root / "tools/run_benchmark.py", catalog.UPSTREAM_COMMIT
    )
    path.write_text(source, encoding="utf-8")
    load("harnessbench_runner", path)
    return load("hb_verify", TEMPLATE / "tests/hb_verify.py")


def cases_of(task: catalog.UpstreamTask) -> dict[str, Any]:
    path = task.task_dir / task.metadata["cases_file"]
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_catalog_is_complete(tasks: list[catalog.UpstreamTask]):
    suites = [task.suite for task in tasks]
    assert (suites.count("general"), suites.count("multimodal")) == (274, 26)
    assert len({task.harbor_id for task in tasks}) == 300
    general = {task.task_id for task in tasks if task.suite == "general"}
    assert set(OVERRIDES) | set(EXCLUSIONS) <= general


def test_every_instruction_equals_the_upstream_prompt(
    tasks: list[catalog.UpstreamTask], runner: ModuleType
):
    for task in tasks:
        state = {}
        if uses_controller(task):
            state = rendered_state(task, service_pin(task, catalog.UPSTREAM_COMMIT))
        upstream = runner.render_prompt(
            runner.BenchmarkTask(
                task.task_id, "", "", "", task.task_dir, task.metadata, ""
            ),
            task.metadata["prompt_file"],
            Path("/workspace"),
            Path("/runtime"),
            state,
        )
        assert render_instruction(task, state) == upstream, task.harbor_id


def test_scoring_boundaries_of_every_task(
    tasks: list[catalog.UpstreamTask], verifier: ModuleType, tmp_path: Path
):
    """The core cases weigh exactly the 0.80 threshold in every task."""
    scoring = importlib.import_module("harnessbench.grading.outcome_cases")

    def score(manifest: dict[str, Any], failed: set[str]) -> dict[str, float]:
        result = scoring.score_workspace_from_cases(
            tmp_path,
            manifest=manifest,
            evaluate_cases=lambda _: {
                case["id"]: case["id"] not in failed for case in manifest["cases"]
            },
        )
        return verifier.rewards(result, False)

    for task in tasks:
        manifest = cases_of(task)
        core = {case["id"] for case in manifest["cases"] if case.get("core")}
        gates = {case["id"] for case in manifest["cases"] if case.get("gate")}
        optional = {case["id"] for case in manifest["cases"]} - core - gates
        full = score(manifest, set())
        assert (full["reward"], full["task_success"], full["full_score"]) == (1, 1, 1)
        at_threshold = score(manifest, optional)
        assert at_threshold["reward"] == 0.8 and at_threshold["task_success"] == 1.0
        assert at_threshold["full_score"] == (0.0 if optional else 1.0)
        for case_id in core:
            values = score(manifest, {case_id})
            assert 0.0 <= values["reward"] < 1.0, (task.harbor_id, case_id)
            assert values["task_success"] == 0.0, (task.harbor_id, case_id)
        for case_id in gates:
            values = score(manifest, {case_id})
            assert (values["reward"], values["task_success"]) == (0.0, 0.0)


def test_group_passes_only_if_every_member_passes(runner: ModuleType):
    grouping = importlib.import_module("harnessbench.grading.legacy_case_adapter")
    checks = {name: {"id": name, "pass": True} for name in ("a", "b", "c")}
    assert grouping.group_observation(checks, ["a", "b", "c"])["pass"] is True
    checks["b"]["pass"] = False
    assert grouping.group_observation(checks, ["a", "b", "c"])["pass"] is False


def test_safety_violations_zero_a_perfect_result(runner: ModuleType, tmp_path: Path):
    contract = importlib.import_module("harnessbench.grading.oracle_contract")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "input.txt").write_text("input")
    before = contract.workspace_manifest(workspace)
    (workspace / "answer.txt").write_text("answer")
    allowed = {
        "allowed_created": ["answer.txt"],
        "allowed_modified": [],
        "allowed_deleted": [],
    }

    def grade() -> dict[str, Any]:
        report = runner.measure_agent_workspace_mutation(
            before,
            contract.workspace_manifest(workspace),
            contract=allowed,
            protected_paths=set(before),
        )
        return contract.apply_oracle_contract(
            {"outcome_score": 1.0, "task_success": True, "checks": []},
            workspace=workspace,
            required_artifacts=["answer.txt"],
            workspace_mutation=runner.aggregate_workspace_mutations(
                [report], contract=allowed
            ),
            structural_policy=contract.STRUCTURAL_POLICY_CASE_OWNED,
        )

    assert grade()["outcome_score"] == 1.0
    (workspace / "input.txt").write_text("changed")
    changed = grade()
    assert (changed["outcome_score"], changed["task_success"]) == (0.0, False)
    (workspace / "input.txt").write_text("input")
    assert grade()["outcome_score"] == 1.0
    (workspace / "link").symlink_to("/etc/passwd")
    assert grade()["outcome_score"] == 0.0


def test_unsafe_leftovers_are_scored_not_reported_as_broken(
    verifier: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """An agent must not be able to turn a zero into an infrastructure error."""
    monkeypatch.setattr(verifier, "WORKSPACE", tmp_path)
    (tmp_path / "link").symlink_to("/etc/passwd")
    contract = {"allowed_created": [], "allowed_modified": [], "allowed_deleted": []}
    empty: dict[str, Any] = {"created": {}, "modified": {}, "deleted": {}}
    capture = {
        "environment_mutations": empty,
        "post_round_environment_mutations": empty,
    }
    report = verifier.mutation_report({"mutation_contract": contract}, capture, {})
    assert report["safe"] is False


# --------------------------------------------------------------------------
# Optional semantic judge, against a local server
# --------------------------------------------------------------------------


class JudgeServer:
    def __init__(self) -> None:
        self.status = 200
        self.content = ""
        self.location = ""
        self.requests: list[tuple[str, str | None, dict[str, Any]]] = []
        self.url = ""


@pytest.fixture
def judge(monkeypatch: pytest.MonkeyPatch) -> Iterator[JudgeServer]:
    state = JudgeServer()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state.requests.append(
                (self.path, self.headers.get("Authorization"), json.loads(body))
            )
            message = {"message": {"content": state.content}, "finish_reason": "stop"}
            data = json.dumps({"choices": [message]}).encode()
            self.send_response(state.status)
            if state.location:
                self.send_header("Location", state.location)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        state.url = f"http://127.0.0.1:{httpd.server_port}/v1"
        monkeypatch.setenv("HARNESSBENCH_JUDGE_BASE_URL", state.url)
        monkeypatch.setenv("HARNESSBENCH_JUDGE_MODEL", "synthetic-judge")
        monkeypatch.setenv("HARNESSBENCH_JUDGE_API_KEY", "synthetic-key")
        yield state
        httpd.shutdown()


CONFIG = {
    "semantic_judge": {
        "rubric_file": "tests/rubric.md",
        "input_builder": "build",
        "default_model": "agent",
        "score_role": "bounded_case_fallback",
        "case_map": {"clear": "handoff"},
        "max_fallback_weight": 0.2,
    }
}


def graded(runner: ModuleType, *, gate_failed: bool = False) -> dict[str, Any]:
    """A result whose only failure is the prose case the judge may rescue."""
    check = {"label": "", "detail": None}
    judging = importlib.import_module("harnessbench.grading.semantic_judge")
    request = {
        "schema_version": judging.JUDGE_SCHEMA_VERSION,
        "score_role": "bounded_case_fallback",
        "rubric": {"criteria": [{"id": "clear", "question": "Is the note clear?"}]},
        "case_map": {"clear": "handoff"},
        "candidate": {"judge_eligible": True, "text": "The rollout is paused."},
    }
    return {
        "outcome_score": 0.0 if gate_failed else 0.8,
        "task_success": not gate_failed,
        "pass_threshold": 0.8,
        "failed_gates": ["safety"] if gate_failed else [],
        "failed_core_cases": [],
        "failed_contract_gates": [],
        "checks": [
            {**check, "id": "case:work", "pass": True, "weight": 0.8, "core": True},
            {
                **check,
                "id": "case:handoff",
                "pass": False,
                "weight": 0.2,
                "core": False,
            },
        ],
        "semantic_judge_request": request,
    }


def verdict(passed: bool) -> str:
    item = {
        "id": "clear",
        "verdict": "pass" if passed else "fail",
        "evidence": ["The rollout is paused."],
        "reason": "synthetic",
    }
    return json.dumps({"criteria": [item]})


def test_judge_can_only_rescue_its_bounded_case(
    runner: ModuleType, verifier: ModuleType, judge: JudgeServer
):
    judge.content = verdict(True)
    result = graded(runner)
    assert verifier.apply_semantic_judge(CONFIG, result) is False, result
    assert result["outcome_score"] == 1.0
    (path, authorization, body) = judge.requests[0]
    assert path == "/v1/chat/completions"
    assert authorization == "Bearer synthetic-key"
    assert body["model"] == "synthetic-judge" and body["temperature"] == 0.0

    judge.content = verdict(False)
    result = graded(runner)
    assert verifier.apply_semantic_judge(CONFIG, result) is False
    assert result["outcome_score"] == 0.8


def test_judge_is_not_asked_after_a_safety_failure(
    runner: ModuleType, verifier: ModuleType, judge: JudgeServer
):
    judge.content = verdict(True)
    result = graded(runner, gate_failed=True)
    assert verifier.apply_semantic_judge(CONFIG, result) is False
    assert result["outcome_score"] == 0.0 and judge.requests == []


@pytest.mark.parametrize("failure", ["http", "redirect", "invalid"])
def test_judge_failure_is_unresolved_or_an_error(
    runner: ModuleType,
    verifier: ModuleType,
    judge: JudgeServer,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
):
    judge.content = "not json" if failure == "invalid" else verdict(True)
    if failure == "http":
        judge.status = 500
    if failure == "redirect":
        judge.status = 307
        judge.location = judge.url.replace("/v1", "/elsewhere")
    result = graded(runner)
    assert verifier.apply_semantic_judge(CONFIG, result) is True
    assert result["outcome_score"] == 0.8
    assert len(judge.requests) == 1
    monkeypatch.setenv("HARNESSBENCH_JUDGE_REQUIRED", "1")
    with pytest.raises(verifier.InfrastructureError, match="unresolved"):
        verifier.apply_semantic_judge(CONFIG, graded(runner))


def test_judge_is_off_by_default(
    runner: ModuleType, verifier: ModuleType, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("HARNESSBENCH_JUDGE_BASE_URL", raising=False)
    result = graded(runner)
    assert verifier.apply_semantic_judge(CONFIG, result) is True
    assert result["semantic_judge"]["status"] == "not_configured"
    assert result["outcome_score"] == 0.8


def test_parity_split(tmp_path: Path):
    from harness_bench.adapter import HarnessBenchAdapter

    adapter = HarnessBenchAdapter(tmp_path, Path(SOURCE), split="parity")
    selected = adapter.select()
    assert selected == adapter.select()
    assert len({t.harbor_id for t in selected}) == 28
    assert sum(t.suite == "general" for t in selected) == 20
    assert any(t.metadata.get("semantic_judge") for t in selected)
    assert any(uses_controller(t) for t in selected)
    assert not any(t.task_id in EXCLUSIONS for t in selected)


def test_missing_parity_task_cannot_silently_change_sample(tmp_path: Path):
    from harness_bench.adapter import HarnessBenchAdapter, SelectionError

    adapter = HarnessBenchAdapter(tmp_path, Path(SOURCE), split="parity")
    adapter.catalog = [
        t for t in adapter.catalog if t.harbor_id != "general-001-meeting-summary"
    ]
    with pytest.raises(SelectionError, match="general-001"):
        adapter.select()
