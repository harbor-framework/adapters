"""Score one submitted directory with the pinned per-task verifier."""

import argparse
import importlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core import config
from core.document_validator import _check_one_dir
from core.result_store import build_system_result
from core.validation_issue import Severity
from core.worker import run_verifier

HERE = Path(__file__).resolve().parent


def score(number, output, backend):
    if number in config.COM_REQUIRED_VERIFIER_IDS and backend == "native" and os.name != "nt":
        raise RuntimeError("Native layout replay requires Windows with Microsoft Word")
    started = datetime.now(timezone.utc).isoformat()
    if not output.is_dir():
        return {"status": "ok", "dim1_pass": False, "dim1_reason": "No output directory"}
    issues = _check_one_dir(number, output)
    if any(i.severity == Severity.FATAL or i.code in {"DIR_EMPTY", "NO_VALID_DOC"} for i in issues):
        return {"status": "ok", "dim1_pass": False, "dim1_reason": [i.message for i in issues]}
    module_name = f"officeval_{number}_verifier"
    if number not in config.COM_REQUIRED_VERIFIER_IDS or backend == "native":
        return run_verifier(
            number, HERE / (module_name + ".py"), output, started, com_enabled=(os.name == "nt")
        )
    from layout import libreoffice_layout

    module = importlib.import_module(module_name)
    start = time.monotonic()
    with libreoffice_layout(number, module):
        raw = module.evaluate(str(output))
    return build_system_result(
        number, raw, raw["status"], raw.get("error"), time.monotonic() - start, started
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("/workspace/output"))
    parser.add_argument("--logs", type=Path, default=Path("/logs/verifier"))
    parser.add_argument("--backend", choices=("linux", "native"), default="linux")
    args = parser.parse_args()
    args.logs.mkdir(parents=True, exist_ok=True)
    (args.logs / "reward.txt").unlink(missing_ok=True)
    (args.logs / "details.json").unlink(missing_ok=True)
    number = (HERE / "id.txt").read_text().strip()
    result = score(number, args.output.resolve(), args.backend)
    (args.logs / "details.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if result["status"] != "ok":
        raise RuntimeError(f"Verifier {result['status']}: {result.get('error')}")
    reward = max(0, result["total_score"]) / result["max_score"] if result["dim1_pass"] else 0.0
    if not 0 <= reward <= 1:
        raise ValueError(f"Invalid upstream reward {reward}")
    (args.logs / "reward.txt").write_text(f"{reward}\n")


if __name__ == "__main__":
    main()
