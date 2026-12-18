"""Generated tasks must not depend on filesystem enumeration order."""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from adapter import CRUSTBenchAdapter


def _ordered(method, reverse):
    return lambda *a, **kw: iter(sorted(method(*a, **kw), reverse=reverse))


def _generate_in_order(
    benchmark_root: Path, out: Path, reverse: bool
) -> dict[str, str]:
    # Force both runs to a known order; native order is arbitrary on Linux.
    with (
        patch.object(Path, "glob", _ordered(Path.glob, reverse)),
        patch.object(Path, "rglob", _ordered(Path.rglob, reverse)),
        patch.object(Path, "iterdir", _ordered(Path.iterdir, reverse)),
    ):
        return _generate(benchmark_root, out)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _make_benchmark(root: Path) -> None:
    cproj = root / "datasets" / "CBench" / "demo"
    for name in ("src/b.c", "src/a.c", "src/sub/c.c", "include/b.h", "include/a.h"):
        _write(cproj / name, f"/* {name} */\n")
    rproj = root / "datasets" / "RBench" / "demo"
    _write(rproj / "Cargo.toml", '[package]\nname = "demo"\n')
    _write(rproj / "src/lib.rs", "pub mod alpha;\npub mod beta;\npub mod gamma;\n")
    for name in ("gamma", "alpha", "beta"):
        _write(rproj / f"src/interfaces/{name}.rs", f"// {name}\n")
    for name in ("test_b", "test_a"):
        _write(rproj / f"src/bin/{name}.rs", "fn main() {}\n")


def _generate(benchmark_root: Path, out: Path) -> dict[str, str]:
    adapter = CRUSTBenchAdapter(task_dir=out, benchmark_root=benchmark_root)
    adapter.generate_task("demo", "crustbench-demo")
    return {
        p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in out.rglob("*")
        if p.is_file()
    }


class DeterministicOrderTests(unittest.TestCase):
    def test_reversed_enumeration_produces_identical_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_benchmark(root / "bench")
            forward = _generate_in_order(root / "bench", root / "forward", False)
            backward = _generate_in_order(root / "bench", root / "backward", True)

        self.assertTrue(forward)
        self.assertEqual(forward, backward)


if __name__ == "__main__":
    unittest.main()
