import hashlib
import io
import json
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

RUNTIME = Path(__file__).parents[1] / "src/flashinfer_bench/runtime"
sys.path.insert(0, str(RUNTIME))
import assets
import evaluate


def test_tensor_download_symlinks_retries_auth_and_atomic_checksum(
    tmp_path, monkeypatch
):
    root, cache = tmp_path / "data", tmp_path / "cache"
    sha = hashlib.sha256(b"tensor").hexdigest()
    manifest = {
        "dataset_revision": "pin",
        "blobs": {"blob/x": {"sha256": sha, "size": 6}},
    }
    monkeypatch.setenv("HF_TOKEN", "hf_secret_token")
    monkeypatch.setattr(assets.time, "sleep", lambda _: None)
    seen_requests = []

    def flaky_download(req, timeout=None):
        seen_requests.append((req.full_url, req.get_header("Authorization")))
        if len(seen_requests) == 1:
            raise urllib.error.URLError("transient network blip")
        return io.BytesIO(b"tensor")

    monkeypatch.setattr(assets.urllib.request, "urlopen", flaky_download)
    assets.prepare(root, manifest, cache)
    assert len(seen_requests) == 2
    assert seen_requests[0][1] == "Bearer hf_secret_token"
    target = root / "blob/x"
    assert target.is_symlink()
    assert target.resolve() == (cache / sha).resolve()
    assert target.read_bytes() == b"tensor"

    def unexpected_download(*args, **kwargs):
        pytest.fail("Existing cached tensors must not be downloaded again")

    monkeypatch.setattr(assets.urllib.request, "urlopen", unexpected_download)
    assets.prepare(root, manifest, cache)

    # Corrupt existing cache entry must fail verification.
    (cache / sha).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        assets.prepare(root, manifest, cache)

    # Corrupt fresh download must be rejected atomically without poisoning cache.
    (cache / sha).unlink()
    monkeypatch.setattr(
        assets.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"broken")
    )
    with pytest.raises(ValueError, match="checksum"):
        assets.prepare(root, manifest, cache)
    assert not (cache / sha).exists()
    assert not list(cache.glob("*.tmp"))


def test_delegates_scoring_including_baseline_failures_and_rejects_missing_traces():
    candidate = NS(name="candidate", definition="def")
    baseline = NS(name="base")
    rows = [
        NS(solution=name, workload=NS(uuid="w"), evaluation=NS(status="PASSED"))
        for name in ["base", "candidate"]
    ]
    calls = []

    def score(name, baseline_author):
        calls.append((name, baseline_author))
        return NS(avg_speedup=2.75)

    result = NS(traces={"def": rows}, get_solution_score=score)
    assert evaluate.score_result(result, candidate, baseline, ["w"]).avg_speedup == 2.75
    assert calls == [("candidate", "baseline")]
    with pytest.raises(RuntimeError, match="Incomplete"):
        evaluate.score_result(result, candidate, baseline, ["w", "missing"])
    rows[0].evaluation.status = "RUNTIME_ERROR"
    assert evaluate.score_result(result, candidate, baseline, ["w"]).avg_speedup == 2.75
    assert len(calls) == 2
    rows[1].evaluation = None
    with pytest.raises(RuntimeError, match="Missing evaluation"):
        evaluate.score_result(result, candidate, baseline, ["w"])


@pytest.mark.parametrize(
    "case",
    ["missing", "malformed", "wrong-definition", "baseline-author", "baseline-name"],
)
def test_bad_or_missing_submission_scores_zero_reward(tmp_path, monkeypatch, case):
    import flashinfer_bench

    task = tmp_path / "tests"
    task.mkdir()
    (task / "manifest.json").write_text(
        json.dumps(
            {
                "definition": "rmsnorm_h128",
                "target_gpu": "B200",
                "workload_uuids": ["w1"],
                "blobs": {},
            }
        )
    )
    (task / "baseline.json").write_text(
        json.dumps(
            {"name": "base_sol", "definition": "rmsnorm_h128", "author": "baseline"}
        )
    )

    class StubSolution:
        def __init__(self, name, definition, author):
            self.name = name
            self.definition = definition
            self.author = author

        @classmethod
        def model_validate_json(cls, raw):
            data = json.loads(raw)
            if not isinstance(data, dict) or "name" not in data:
                raise ValueError("missing required fields")
            return cls(data["name"], data["definition"], data["author"])

    solution_path = tmp_path / "solution.json"
    if case == "malformed":
        solution_path.write_text("{not-json")
    elif case == "wrong-definition":
        solution_path.write_text(
            json.dumps({"name": "cand", "definition": "other", "author": "agent"})
        )
    elif case == "baseline-author":
        solution_path.write_text(
            json.dumps(
                {"name": "cand", "definition": "rmsnorm_h128", "author": "baseline"}
            )
        )
    elif case == "baseline-name":
        solution_path.write_text(
            json.dumps(
                {"name": "base_sol", "definition": "rmsnorm_h128", "author": "agent"}
            )
        )

    monkeypatch.setattr(flashinfer_bench, "Solution", StubSolution, raising=False)
    monkeypatch.setattr(flashinfer_bench, "Benchmark", object, raising=False)
    monkeypatch.setattr(flashinfer_bench, "BenchmarkConfig", object, raising=False)
    monkeypatch.setattr(
        flashinfer_bench,
        "TraceSet",
        NS(from_path=lambda path: NS(definitions={}, workloads={})),
        raising=False,
    )
    monkeypatch.setattr(evaluate, "check_gpu", lambda target: None)
    monkeypatch.setattr(evaluate, "prepare", lambda *args: None)

    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "reward.txt").write_text("999\n")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate.py",
            "--task",
            str(task),
            "--solution",
            str(solution_path),
            "--output",
            str(logs),
        ],
    )
    evaluate.main()
    assert (logs / "reward.txt").read_text() == "0.0\n"
    assert (logs / "submission_error.json").is_file()


@pytest.mark.parametrize("fault", ["gpu-mismatch", "corrupt-tensor", "corrupt-dataset"])
def test_infra_failure_never_scores_zero_even_when_submission_is_missing(
    tmp_path, monkeypatch, fault
):
    import flashinfer_bench

    task = tmp_path / "tests"
    task.mkdir()
    (task / "manifest.json").write_text(
        json.dumps(
            {
                "definition": "rmsnorm_h128",
                "target_gpu": "B200",
                "workload_uuids": ["w1"],
                "blobs": {},
            }
        )
    )
    (task / "baseline.json").write_text(
        json.dumps(
            {"name": "base_sol", "definition": "rmsnorm_h128", "author": "baseline"}
        )
    )

    class StubSolution:
        @classmethod
        def model_validate_json(cls, raw):
            d = json.loads(raw)
            return NS(name=d["name"], definition=d["definition"], author=d["author"])

    monkeypatch.setattr(flashinfer_bench, "Solution", StubSolution, raising=False)
    monkeypatch.setattr(flashinfer_bench, "Benchmark", object, raising=False)
    monkeypatch.setattr(flashinfer_bench, "BenchmarkConfig", object, raising=False)

    if fault == "gpu-mismatch":
        monkeypatch.setattr(
            evaluate,
            "check_gpu",
            lambda target: (_ for _ in ()).throw(RuntimeError("Requested GPU 'B200'")),
        )
        monkeypatch.setattr(evaluate, "prepare", lambda *args: None)
        monkeypatch.setattr(
            flashinfer_bench,
            "TraceSet",
            NS(from_path=lambda path: NS()),
            raising=False,
        )
    elif fault == "corrupt-tensor":
        monkeypatch.setattr(evaluate, "check_gpu", lambda target: None)
        monkeypatch.setattr(
            evaluate,
            "prepare",
            lambda *args: (_ for _ in ()).throw(ValueError("Tensor checksum mismatch")),
        )
        monkeypatch.setattr(
            flashinfer_bench,
            "TraceSet",
            NS(from_path=lambda path: NS()),
            raising=False,
        )
    else:
        monkeypatch.setattr(evaluate, "check_gpu", lambda target: None)
        monkeypatch.setattr(evaluate, "prepare", lambda *args: None)
        monkeypatch.setattr(
            flashinfer_bench,
            "TraceSet",
            NS(
                from_path=lambda path: (_ for _ in ()).throw(
                    RuntimeError("Corrupt dataset")
                )
            ),
            raising=False,
        )

    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "reward.txt").write_text("999\n")
    missing_solution = tmp_path / "does_not_exist.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate.py",
            "--task",
            str(task),
            "--solution",
            str(missing_solution),
            "--output",
            str(logs),
        ],
    )
    with pytest.raises((RuntimeError, ValueError)):
        evaluate.main()
    assert not (logs / "reward.txt").exists()
    assert not (logs / "submission_error.json").exists()


def test_evaluate_runs_baseline_and_candidate_in_separate_benchmark_passes(
    tmp_path, monkeypatch
):
    import flashinfer_bench

    task = tmp_path / "tests"
    (task / "data").mkdir(parents=True)
    (task / "manifest.json").write_text(
        json.dumps(
            {
                "definition": "rmsnorm_h128",
                "target_gpu": "B200",
                "dataset_revision": "pin",
                "workload_uuids": ["w1"],
                "blobs": {},
            }
        )
    )
    (task / "baseline.json").write_text(
        json.dumps(
            {"name": "base_sol", "definition": "rmsnorm_h128", "author": "baseline"}
        )
    )
    solution_path = tmp_path / "solution.json"
    solution_path.write_text(
        json.dumps(
            {"name": "cand_sol", "definition": "rmsnorm_h128", "author": "agent"}
        )
    )

    class StubSolution:
        def __init__(self, name, definition, author):
            self.name = name
            self.definition = definition
            self.author = author

        @classmethod
        def model_validate_json(cls, raw):
            d = json.loads(raw)
            return cls(d["name"], d["definition"], d["author"])

    class StubTrace:
        def __init__(self, solution, uuid):
            self.solution = solution
            self.workload = NS(uuid=uuid)
            self.evaluation = NS(status="PASSED")

        def model_dump_json(self):
            return json.dumps({"solution": self.solution, "uuid": self.workload.uuid})

    class StubTraceSet:
        def __init__(
            self,
            root=None,
            definitions=None,
            workloads=None,
            solutions=None,
            traces=None,
        ):
            self.root = root
            self.definitions = definitions or {}
            self.workloads = workloads or {}
            self.solutions = solutions or {}
            self.traces = traces or {}

        @classmethod
        def from_path(cls, path):
            return cls(
                definitions={"rmsnorm_h128": {}}, workloads={"rmsnorm_h128": ["w1"]}
            )

        def get_solution_score(self, name, baseline_author="baseline"):
            assert name == "cand_sol" and baseline_author == "baseline"
            return NS(
                avg_speedup=1.5,
                model_dump_json=lambda **kw: json.dumps({"avg_speedup": 1.5}),
            )

    passes = []

    class StubBenchmark:
        def __init__(self, data, config):
            sols = data.solutions["rmsnorm_h128"]
            assert len(sols) == 1, "Baseline and candidate must run in separate passes"
            self.solution = sols[0]
            self.closed = False
            passes.append(self)

        def run_all(self, dump_traces=False):
            return StubTraceSet(
                traces={"rmsnorm_h128": [StubTrace(self.solution.name, "w1")]}
            )

        def close(self):
            self.closed = True

    monkeypatch.setattr(flashinfer_bench, "Solution", StubSolution, raising=False)
    monkeypatch.setattr(flashinfer_bench, "TraceSet", StubTraceSet, raising=False)
    monkeypatch.setattr(flashinfer_bench, "Benchmark", StubBenchmark, raising=False)
    monkeypatch.setattr(
        flashinfer_bench,
        "BenchmarkConfig",
        NS(default=lambda: NS(model_dump_json=lambda **kw: "{}")),
        raising=False,
    )
    monkeypatch.setattr(evaluate, "check_gpu", lambda target: None)
    monkeypatch.setattr(evaluate, "prepare", lambda *args: None)

    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate.py",
            "--task",
            str(task),
            "--solution",
            str(solution_path),
            "--output",
            str(logs),
        ],
    )
    evaluate.main()
    assert [p.solution.name for p in passes] == ["base_sol", "cand_sol"]
    assert all(p.closed for p in passes)
    assert (logs / "reward.txt").read_text() == "1.5\n"
    assert len((logs / "traces.jsonl").read_text().splitlines()) == 2
