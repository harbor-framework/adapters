"""CPU tests for transport/retry boundaries and upstream KernelGenerator patches."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

RUNTIME = Path(__file__).parents[1] / "src/flashinfer_bench/runtime"
sys.path.insert(0, str(RUNTIME))
import assets
import generate


@pytest.fixture
def driver(tmp_path, monkeypatch):
    import flashinfer_bench

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"target_gpu": "B200", "definition": "test"}))
    output = tmp_path / "solution.json"
    output.write_text("stale")
    monkeypatch.setattr(assets, "check_gpu", lambda target: None)
    monkeypatch.setattr(assets, "prepare", lambda *args: None)
    data = NS(definitions={"test": object()})
    monkeypatch.setattr(
        flashinfer_bench, "TraceSet", NS(from_path=lambda path: data), raising=False
    )
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate.py",
            "--manifest",
            str(manifest),
            "--output",
            str(output),
            "--model",
            "exact-model",
            "--seed",
            "17",
        ],
    )
    calls = []

    def install(outcomes):
        class KernelGenerator:
            def __init__(self, **kwargs):
                assert kwargs["use_ffi"] is False
                assert kwargs["reasoning_effort"] == "high"
                assert kwargs["model_name"] == "exact-model"

            def generate(self, traces, definition, gen_rounds):
                assert traces is data and definition is data.definitions["test"]
                assert gen_rounds == 10
                calls.append(True)
                result = outcomes[len(calls) - 1]
                if isinstance(result, Exception):
                    raise result
                return result

        monkeypatch.setitem(
            sys.modules, "kernel_generator", NS(KernelGenerator=KernelGenerator)
        )

    return output, calls, install


def test_generation_retries_upstream_exceptions_only(driver):
    output, calls, install = driver
    install(
        [
            RuntimeError("first generation failed"),
            NS(model_dump_json=lambda **kw: '{"ok": true}'),
        ]
    )
    generate.main()
    assert len(calls) == 2
    assert json.loads(output.read_text()) == {"ok": True}


def test_saving_failure_never_retries_generation(driver, monkeypatch):
    output, calls, install = driver
    install([NS(model_dump_json=lambda **kw: "{}")])

    def fail_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", fail_write)
    with pytest.raises(OSError, match="disk full"):
        generate.main()
    assert len(calls) == 1
    assert not output.exists()


def test_failed_preflight_cannot_leave_stale_submission(driver, monkeypatch):
    output, calls, install = driver
    install([])

    def fail_gpu(target):
        raise RuntimeError("no CUDA")

    monkeypatch.setattr(assets, "check_gpu", fail_gpu)
    with pytest.raises(RuntimeError, match="no CUDA"):
        generate.main()
    assert not output.exists() and not calls


@pytest.mark.parametrize(
    "model,effort,expected",
    [
        ("gpt-6.1-sol", "high", True),
        ("openai/gpt-6.1-sol", "high", True),
        ("gpt-5-2025-08-07", "medium", True),
        ("o3-mini", "low", True),
        ("o4-mini", "high", True),
        ("gpt-6.1-sol", "none", False),
        ("gpt-4o", "high", False),
    ],
)
def test_uses_responses_reasoning(model, effort, expected):
    assert generate.uses_responses_reasoning(model, effort) is expected


def test_patched_generator_fixes_dps_cuda_binding_hash_and_reasoning_effort():
    import hashlib

    responses_calls = []
    chat_calls = []

    class FrozenSpec:
        def __init__(self, language, destination_passing_style=True, binding=None):
            object.__setattr__(self, "language", language)
            object.__setattr__(
                self, "destination_passing_style", destination_passing_style
            )
            object.__setattr__(self, "binding", binding)

        def __setattr__(self, name, value):
            raise TypeError("FrozenSpec is immutable")

        def model_dump(self):
            return {
                "language": self.language,
                "destination_passing_style": self.destination_passing_style,
                "binding": self.binding,
            }

    class FrozenSolution:
        """Mirrors upstream frozen Solution whose _hash_cache is memoized at init."""

        def __init__(self, spec):
            object.__setattr__(self, "spec", spec)
            object.__setattr__(self, "_hash_cache", self._compute_hash())

        def __setattr__(self, name, value):
            raise TypeError("FrozenSolution is immutable")

        def _compute_hash(self):
            h = hashlib.sha1()
            h.update((self.spec.language + "|" + (self.spec.binding or "")).encode())
            return h.hexdigest()

        def hash(self):
            return self._hash_cache

        def model_dump(self):
            return {"spec": self.spec.model_dump()}

        @classmethod
        def model_validate(cls, data):
            return cls(spec=FrozenSpec(**data["spec"]))

    class FakeBaseGenerator:
        def __init__(self, **kwargs):
            self.model_name = kwargs["model_name"]
            self.language = kwargs["language"]
            self.reasoning_effort = kwargs["reasoning_effort"]
            self.use_ffi = kwargs["use_ffi"]

            async def responses_create(**kw):
                responses_calls.append(kw)
                return NS(output_text="def run(x): return x")

            async def chat_create(**kw):
                chat_calls.append(kw)
                return NS(choices=[NS(message=NS(content="def run(x): return x"))])

            self.client = NS(
                responses=NS(create=responses_create),
                chat=NS(completions=NS(create=chat_create)),
            )

        def _clean_generated_code(self, text):
            return text.strip()

        async def _generate_code_from_prompt(self, prompt):
            resp = await self.client.chat.completions.create(
                model=self.model_name, messages=[{"role": "user", "content": prompt}]
            )
            return {
                "raw": resp.choices[0].message.content,
                "cleaned": resp.choices[0].message.content,
            }

        def _create_solution_from_code(
            self, code, definition, round_num, candidate_idx=0
        ):
            return FrozenSolution(
                spec=FrozenSpec(
                    language=self.language,
                    destination_passing_style=True,
                    binding=None,
                )
            )

    triton_gen = generate.make_generator(
        FakeBaseGenerator,
        model_name="gpt-6.1-sol",
        language="triton",
        reasoning_effort="high",
        use_ffi=False,
    )
    out = asyncio.run(triton_gen._generate_code_from_prompt("prompt"))
    assert out["cleaned"] == "def run(x): return x"
    assert responses_calls == [
        {"model": "gpt-6.1-sol", "input": "prompt", "reasoning": {"effort": "high"}}
    ]
    assert not chat_calls
    triton_sol = triton_gen._create_solution_from_code("code", None, 1)
    assert triton_sol.spec.destination_passing_style is False
    assert triton_sol.spec.binding is None
    assert triton_sol.hash() == triton_sol._compute_hash()

    cuda_gen = generate.make_generator(
        FakeBaseGenerator,
        model_name="gpt-4o",
        language="cuda",
        reasoning_effort="high",
        use_ffi=False,
    )
    asyncio.run(cuda_gen._generate_code_from_prompt("prompt"))
    assert len(chat_calls) == 1
    unpatched_cuda_hash = FrozenSolution(
        spec=FrozenSpec(language="cuda", destination_passing_style=True, binding=None)
    ).hash()
    cuda_sol = cuda_gen._create_solution_from_code("code", None, 1)
    assert cuda_sol.spec.destination_passing_style is False
    assert cuda_sol.spec.binding == "torch"
    assert cuda_sol.hash() == cuda_sol._compute_hash()
    assert cuda_sol.hash() != unpatched_cuda_hash
