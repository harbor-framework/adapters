from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest


@pytest.fixture
def runner():
    path = Path(__file__).resolve().parents[1] / "scripts" / "run_original_parity.py"
    spec = importlib.util.spec_from_file_location("openrca_original_parity", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task(tmp_path: Path, *, system: str = "Bank", multi: bool = False) -> Path:
    task = tmp_path / "task"
    telemetry = task / "environment" / "telemetry"
    locations = ["2021_03_04", "2021_03_05"] if multi else [""]
    for location in locations:
        directory = telemetry / location / "metric"
        directory.mkdir(parents=True)
        (directory / "metric.csv").write_text(f"timestamp,value\n1,{location}\n")
    (task / "tests").mkdir()
    (task / "tests" / "scoring_points.txt").write_text("private answer")
    (task / "solution").mkdir()
    (task / "solution" / "ground_truth.json").write_text('{"secret": true}')
    (task / "task.toml").write_text(f'source_id = "{system}-0"\n')
    (task / "instruction.md").write_text(
        "## Task\nOn March 4, 2021, find the root cause.\n\n"
        "## Available Telemetry\nTelemetry data.\n"
    )
    return task


@pytest.mark.parametrize("multi", [False, True])
def test_stages_only_task_telemetry_in_dated_directories(runner, tmp_path, multi):
    task = _task(tmp_path, system="Market/cloudbed-1", multi=multi)
    root = tmp_path / "staged"
    runner._prepare_task_dataset(task, root)
    telemetry = root / "Market/cloudbed-1/telemetry"
    dates = sorted(item.name for item in telemetry.iterdir())
    assert dates == (["2021_03_04", "2021_03_05"] if multi else ["2021_03_04"])
    for date in dates:
        assert (telemetry / date / "metric/metric.csv").is_file()
    assert not list(root.rglob("scoring_points.txt"))
    assert not list(root.rglob("ground_truth.json"))
    assert not any(path.is_symlink() for path in root.rglob("*"))


def test_single_date_requires_known_source_date(runner, tmp_path):
    task = _task(tmp_path)
    (task / "instruction.md").write_text("## Task\nFind the root cause.\n")
    with pytest.raises(ValueError, match="Cannot determine telemetry date"):
        runner._prepare_task_dataset(task, tmp_path / "staged")


@pytest.mark.parametrize("fail", [False, True])
def test_run_task_injects_task_dataset_and_removes_it(
    runner, tmp_path, monkeypatch, fail
):
    task = _task(tmp_path)
    staged = []
    controller = ModuleType("rca.baseline.rca_agent.controller")

    class Sandbox:
        def __init__(self, dataset_root):
            staged.append(dataset_root)
            assert (
                dataset_root / "Bank/telemetry/2021_03_04/metric/metric.csv"
            ).exists()
            assert not list(dataset_root.rglob("scoring_points.txt"))
            assert not list(dataset_root.rglob("ground_truth.json"))

    controller.SandboxedKernel = Sandbox
    agent_module = ModuleType("rca.baseline.rca_agent.rca_agent")

    class Agent:
        def __init__(self, ap, bp):
            pass

        def run(self, instruction, logger, max_step, max_turn):
            controller.SandboxedKernel()
            if fail:
                raise RuntimeError("simulated agent failure")
            return '{"answer": 1}', [], []

    agent_module.RCA_Agent = Agent
    evaluate_module = ModuleType("main.evaluate")
    evaluate_module.evaluate = lambda prediction, points: ([], [], 1.0)
    names = [
        "main",
        "rca",
        "rca.baseline",
        "rca.baseline.rca_agent",
        "rca.baseline.rca_agent.prompt",
        "rca.baseline.rca_agent.prompt.agent_prompt",
        "rca.baseline.rca_agent.prompt.basic_prompt_Bank",
    ]
    for name in names:
        module = ModuleType(name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, name, module)
    for name, module in {
        "main.evaluate": evaluate_module,
        controller.__name__: controller,
        agent_module.__name__: agent_module,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    args = SimpleNamespace(
        log_level="INFO",
        timeout=10,
        controller_max_step=1,
        controller_max_turn=1,
        include_prompts=False,
    )
    result = runner.run_task(task, args)
    assert result["status"] == ("exception" if fail else "completed")
    assert result["score"] == (0.0 if fail else 1.0)
    if not fail:
        assert json.loads(result["prediction"]) == {"answer": 1}
    assert len(staged) == 1
    assert not staged[0].exists()
    assert controller.SandboxedKernel is Sandbox
