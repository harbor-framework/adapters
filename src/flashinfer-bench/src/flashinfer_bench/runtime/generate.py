"""Invoke the pinned example with symmetric upstream bugfixes; usable on both parity sides."""

import argparse
import json
import os
import random
import sys
from pathlib import Path

from assets import DEFAULT_CACHE

REASONING_MODEL_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def uses_responses_reasoning(model_name: str, reasoning_effort: str | None) -> bool:
    """Match OpenAI reasoning models (with or without provider prefix) when effort is set."""
    if not reasoning_effort or reasoning_effort.lower() == "none":
        return False
    bare = model_name.rsplit("/", 1)[-1].lower()
    return bare.startswith(REASONING_MODEL_PREFIXES)


def make_generator(base_cls, **kwargs):
    """Subclass upstream KernelGenerator symmetrically to fix three pinned-commit bugs:

    1. BuildSpec.destination_passing_style defaults to True even though upstream's
       value-returning prompts (TRITON_PROMPT and non-FFI CUDA_PROMPT) emit `return ...`.
    2. Non-FFI CUDA prompts emit PyTorch C++ extensions, but binding=None lets
       BuilderRegistry select TVMFFIBuilder first and reject every candidate.
    3. Upstream hardcodes model_name.startswith(('gpt-5', 'o3')) for reasoning_effort,
       silently dropping reasoning_effort on newer models like gpt-6.1-sol.
    """

    class PatchedKernelGenerator(base_cls):
        async def _generate_code_from_prompt(self, prompt: str):
            if uses_responses_reasoning(self.model_name, self.reasoning_effort):
                response = await self.client.responses.create(
                    model=self.model_name,
                    input=prompt,
                    reasoning={"effort": self.reasoning_effort},
                )
                generated_code = response.output_text.strip()
                return {
                    "raw": generated_code,
                    "cleaned": self._clean_generated_code(generated_code),
                }
            return await super()._generate_code_from_prompt(prompt)

        def _create_solution_from_code(
            self, code, definition, round_num: int, candidate_idx: int = 0
        ):
            solution = super()._create_solution_from_code(
                code, definition, round_num, candidate_idx
            )
            if not self.use_ffi:
                # Reconstruct Solution via model_validate instead of mutating spec
                # in place so frozen Solution.model_post_init recomputes _hash_cache.
                data = solution.model_dump()
                data["spec"]["destination_passing_style"] = False
                if self.language.lower() == "cuda":
                    data["spec"]["binding"] = "torch"
                solution = type(solution).model_validate(data)
            return solution

    return PatchedKernelGenerator(**kwargs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=Path("/opt/flashinfer-bench"))
    p.add_argument("--data", type=Path, default=Path("/workspace/data"))
    p.add_argument("--manifest", type=Path, default=Path("/workspace/manifest.json"))
    p.add_argument("--output", type=Path, default=Path("/workspace/solution.json"))
    p.add_argument("--model", required=True)
    p.add_argument("--language", choices=["triton", "cuda"], default="triton")
    p.add_argument("--rounds", type=int, default=10)
    p.add_argument("--attempts", type=int, default=2)
    p.add_argument("--reasoning-effort", default="high")
    p.add_argument("--seed", type=int)
    args = p.parse_args()
    if args.rounds < 1 or args.attempts < 1:
        p.error("rounds and attempts must be positive")
    args.output.unlink(missing_ok=True)
    sys.path.insert(0, str(args.upstream / "examples/kernel_generator"))
    from assets import check_gpu, prepare
    from kernel_generator import KernelGenerator

    from flashinfer_bench import TraceSet

    manifest = json.loads(args.manifest.read_text())
    check_gpu(manifest["target_gpu"])
    prepare(args.data, manifest, DEFAULT_CACHE)
    traces = TraceSet.from_path(str(args.data))
    if args.seed is not None:
        random.seed(args.seed)
    generator = make_generator(
        KernelGenerator,
        model_name=args.model,
        language=args.language,
        target_gpu=manifest["target_gpu"],
        api_key=os.environ["LLM_API_KEY"],
        base_url=os.environ.get("BASE_URL"),
        reasoning_effort=args.reasoning_effort,
        use_ffi=False,
    )
    for attempt in range(args.attempts):
        try:
            solution = generator.generate(
                traces,
                traces.definitions[manifest["definition"]],
                gen_rounds=args.rounds,
            )
        except Exception:
            if attempt + 1 == args.attempts:
                raise
            print(f"Retrying generation ({attempt + 2}/{args.attempts})", flush=True)
        else:
            # The example driver saves after generation, outside its retry loop.
            # A serialization/disk error must not spend another model attempt.
            args.output.write_text(solution.model_dump_json(indent=2) + "\n")
            return


if __name__ == "__main__":
    main()
