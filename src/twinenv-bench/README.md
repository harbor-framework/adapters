# TwinEnv-Bench Harbor Adapter (v1.1)

Harbor adapter for [**TraceLite-AI/TwinEnv-Bench**](https://github.com/TraceLite-AI/TwinEnv-Bench) (**93 Balanced-3 counterfactual OS environment adaptation tasks** × 2 paired `base` / `target` cells = **186 Harbor tasks**, strictly balanced at 3 tasks per mechanism across 31 verified single-variable OS shift mechanisms).

## Quick Start

```bash
# 1. Build the base sandbox images (+ optional tlsbx-mitm:1 for E4.2 read-only HTTP tasks)
git clone --branch v1.1 https://github.com/TraceLite-AI/TwinEnv-Bench.git
cd TwinEnv-Bench && bash build_images.sh

# 2. Generate all 186 Harbor tasks and dataset.toml
PYTHONPATH=src python3 -m twinenv_bench.main \
  --source-dir /path/to/TwinEnv-Bench \
  --output-dir ./harbor-twinenv-bench

# 3. Verify with Harbor (local path or published Harbor Hub dataset)
harbor run -p harbor-twinenv-bench -a oracle -n 10
# Or run directly from Harbor Hub (after building the base images above):
harbor run -d tracelite-ai/twinenv-bench@v1.1 -a oracle -n 10
```

## Links
- **Harbor Hub Dataset (`v1.1` / `latest`, Public)**: https://hub.harborframework.com/datasets/tracelite-ai/twinenv-bench
- **Source Repository (`v1.1`)**: https://github.com/TraceLite-AI/TwinEnv-Bench (`200ffc50399cad720df0bfbe19847e222fd6907c`)
- **Hugging Face Dataset & 9,423 Sanitized Trajectories**: https://huggingface.co/datasets/TraceLite-AI/TwinEnv-Bench
- **Interactive Leaderboard Space**: https://huggingface.co/spaces/TraceLite-AI/TwinEnv-Bench

## Verification Summary (Harbor v0.26.0)
- **Generated Tasks**: **186 / 186** paired Harbor tasks (`93 base + 93 target`) + `dataset.toml`
- **`harbor lint`**: **0 schema errors** across all 186 tasks (only expected `shared-verifier` and 6 `compose-privileged` / 1 `NET_ADMIN` advisories inherent to in-container `/workspace` grading, ext4 `casefold`/mounts, and `iptables`).
- **4-Profile `nop` Smoke Test**: **8 / 8** (`Mean = 0.000`, `0` exceptions) across `base_container`, `variant_sandbox`, `host_scheduled`, and `host_isolated`.
- **Full 186-Cell `oracle` Verification**: **186 / 186 (`Mean = 1.000`, 0 exceptions, 6m 37s)** across all 5 OS layers (`E1–E5`), all 4 runtime profiles, Docker Compose sidecars (`tlsbx-proxy`, `tlsbx-mitm`), `init: true` zombie reaping (`NV52`), runtime `--tmpfs` initialization (`NV47`), `read_only` volumes, `cap_drop: ALL`, `prlimit`, and `fs-casefold`.
- **Production Coding Agent Validation (`Codex CLI 0.172.0` via Harbor `0.26.0`)**: Executed across 37 twin-cell `base_container` tasks (`74` trials) on `gpt-6.1-sol`: saturates `base` at **100.0% (34/34)** on clean non-`libfaketime` pairs yet drops to **38.2% (13/34)** Target (**32.0%**, `8/25` Deployment-Latent).
