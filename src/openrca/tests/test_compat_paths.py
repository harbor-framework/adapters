from __future__ import annotations

import glob
from pathlib import Path

from openrca.openrca_parity_runner import _prepare_upstream_compat_paths


def _instruction(start: str, end: str) -> str:
    return (
        "## System\nBank (Banking platform.)\n\n"
        "## Task\nOn March 4, 2021, investigate the failure.\n\n"
        f"## Available Telemetry\nThe failure window is {start} to {end}.\n"
    )


def _image_layout(workspace: Path) -> tuple[Path, Path]:
    telemetry = workspace / "telemetry"
    telemetry.mkdir()
    target = workspace / "dataset" / "Bank" / "telemetry"
    target.parent.mkdir(parents=True)
    target.symlink_to(telemetry, target_is_directory=True)
    return telemetry, target


def test_single_day_compat_path_does_not_loop(tmp_path: Path) -> None:
    telemetry, target = _image_layout(tmp_path)
    (telemetry / "metric").mkdir()
    (telemetry / "metric" / "data.csv").write_text("value\n1\n")
    instruction = _instruction("2021-03-04 23:00:00", "2021-03-05 00:00:00")

    _prepare_upstream_compat_paths(instruction, workspace=tmp_path)
    _prepare_upstream_compat_paths(instruction, workspace=tmp_path)

    assert not target.is_symlink()
    assert (target / "2021_03_04" / "metric" / "data.csv").read_text() == "value\n1\n"
    assert not (target / "2021_03_05").exists()
    assert len(glob.glob(str(telemetry / "**" / "*.csv"), recursive=True)) == 1


def test_multiple_days_point_to_their_own_data(tmp_path: Path) -> None:
    telemetry, target = _image_layout(tmp_path)
    for date in ("2021_03_04", "2021_03_05"):
        metric = telemetry / date / "metric"
        metric.mkdir(parents=True)
        (metric / "data.csv").write_text(date)

    _prepare_upstream_compat_paths(
        _instruction("2021-03-04 23:00:00", "2021-03-05 01:00:00"),
        workspace=tmp_path,
    )

    for date in ("2021_03_04", "2021_03_05"):
        assert (target / date / "metric" / "data.csv").read_text() == date
    assert len(glob.glob(str(telemetry / "**" / "*.csv"), recursive=True)) == 2


def test_flat_telemetry_uses_date_from_task_when_window_is_missing(
    tmp_path: Path,
) -> None:
    telemetry, target = _image_layout(tmp_path)
    (telemetry / "metric").mkdir()
    _prepare_upstream_compat_paths(
        "## System\nBank\n\n## Task\nOn March 4, 2021, investigate.\n",
        workspace=tmp_path,
    )
    assert (target / "2021_03_04" / "metric").is_dir()
