"""Launch one reviewed stage from the adapters root. Without --execute, only print the plan."""

import argparse
import hashlib
import os
import shlex
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .adapter import MODELS, SCENARIOS, UPSTREAM_COMMIT
from .parity import HARBOR_VERSION, MODEL, QUALITY_REFERENCE

TASKS = (
    "inference_scenario_a_input_heavy",
    "inference_scenario_b_output_heavy",
    "inference_scenario_c_high_load",
    "inference_scenario_d_general",
)
ALIASES = (
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)
AUDIT = Path("jobs/ib-audit")


def validate_gateway(gateway: str) -> None:
    try:
        url = urlsplit(gateway)
    except ValueError:
        raise ValueError("Invalid ANTHROPIC_BASE_URL") from None
    if url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Set ANTHROPIC_BASE_URL to one HTTPS gateway without credentials, query or fragment")


def launch_env(upstream: Path, stage: str) -> dict[str, str]:
    """Audit names only, before forwarding any settings to Apptainer or Harbor."""
    env = os.environ.copy()
    names = []
    for name in env:
        key = name.removeprefix("APPTAINERENV_").removeprefix("SINGULARITYENV_")
        if key.startswith(("ANTHROPIC_", "CLAUDE_", "INFERENCE_BENCH_")) or key in {
            "MAX_THINKING_TOKENS",
            "AWS_BEARER_TOKEN_BEDROCK",
        }:
            names.append(name)
    AUDIT.mkdir(parents=True, exist_ok=True)
    with (AUDIT / f"{stage}.log").open("a") as log:
        print(" ".join(sorted(names)), file=log)
    unexpected = set(names) - {"ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"}
    if unexpected:
        raise ValueError(f"Unset unexpected host overrides: {', '.join(sorted(unexpected))}")
    token = upstream / "agents/claude_non_api/oauth_token"
    if token.is_file() and token.stat().st_size:
        raise ValueError("Use a checkout without the native judge's OAuth token file")
    gateway = env.get("ANTHROPIC_BASE_URL", "")
    validate_gateway(gateway)
    if not env.get("ANTHROPIC_API_KEY"):
        raise ValueError("Set ANTHROPIC_API_KEY for both agents and judges")
    # Save only a digest of the endpoint. Never fingerprint a credential.
    lock = AUDIT / "gateway.sha256"
    fingerprint = hashlib.sha256(gateway.encode()).hexdigest()
    if stage == "sanity" and not lock.exists():
        with lock.open("x") as stream:
            stream.write(fingerprint)
    if not lock.is_file() or lock.read_text() != fingerprint:
        raise ValueError("Use the gateway selected at sanity")
    # At the pin, a symlink in this path silently loses pre-loaded judge evidence (#6).
    tmp = Path(env.get("TMPDIR") or "/tmp").resolve(strict=True)
    # Harbor requires this name even when the public model is downloaded anonymously.
    env.setdefault("HF_TOKEN", "")
    env.update(
        PYTHON_DOTENV_DISABLED="1",
        UV_NO_ENV_FILE="1",
        INFERENCE_BENCH_TMP_ROOT=str(tmp),
        INFERENCE_BENCH_JUDGE="required",
        INFERENCE_BENCH_QUALITY_SEED="248",
    )
    return env


def native_env(env: dict[str, str]) -> dict[str, str]:
    # run_task.sh and judge_credentials already pass the API key through --cleanenv.
    return {
        **env,
        "APPTAINERENV_ANTHROPIC_BASE_URL": env["ANTHROPIC_BASE_URL"],
        **{f"APPTAINERENV_{key}": MODEL for key in ALIASES},
    }


def prepared_checkout() -> Path:
    root = os.environ.get("INFERENCEBENCH_ROOT")
    if not root:
        raise ValueError("Set INFERENCEBENCH_ROOT to a prepared upstream checkout")
    upstream = Path(root).resolve(strict=True)
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=upstream, text=True).strip() != UPSTREAM_COMMIT:
        raise ValueError(f"Use InferenceBench at {UPSTREAM_COMMIT}")
    paths = ["src/run_task.sh", "src/commit_utils/set_env_vars.sh", "src/disallowed_usage_judge", "agents/claude"]
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--", *paths], cwd=upstream, check=False).returncode:
        raise ValueError("Restore the pinned upstream launch and judge scripts before running")
    return upstream


def check_references(upstream: Path, stage: str) -> None:
    """Check the files that each harness actually copies, including gitignored native data."""
    roots = [] if stage == "stock" else [upstream / "src/eval/inference"]
    scenarios = SCENARIOS[:1] if stage == "sanity" else SCENARIOS
    for scenario in scenarios:
        task = Path("datasets/inferencebench-parity") / f"inferencebench-{scenario}-mistral-7b-21-1337"
        roots.append(task / "environment/inference_eval")
    expected = QUALITY_REFERENCE.read_bytes()
    for root in roots:
        path = root / "baselines/quality" / QUALITY_REFERENCE.name
        if not path.is_file() or path.read_bytes() != expected:
            raise ValueError(f"{path}: missing or different PyTorch quality reference, expected {QUALITY_REFERENCE}")


def run_round(stage: str, execute: bool) -> int:
    stock = stage == "stock"
    job = "ib-stock" if stock else f"ib-parity-{stage}"
    config = "inferencebench_stock.yaml" if stock else "inferencebench_parity.yaml"
    harbor = [
        "uv",
        "run",
        "--project",
        "src/inferencebench",
        "--with",
        f"harbor=={HARBOR_VERSION}",
        "harbor",
        "run",
        "--yes",
        "-c",
        f"src/inferencebench/{config}",
        "--job-name",
        job,
    ]
    tasks = () if stock else TASKS
    if stage == "sanity":
        tasks = TASKS[:1]
        harbor.extend(["-p", "datasets/inferencebench-parity", "-i", "inferencebench-a-mistral-7b-21-1337"])
    commands = [
        [
            "bash",
            "src/run_task.sh",
            task,
            "claude",
            MODELS["mistral-7b"],
            f"ib-{stage}-1",
            "2",
            MODEL,
            "default",
            "21",
            "1337",
        ]
        for task in tasks
    ]
    if not execute:
        for command in [*commands, harbor]:
            print(shlex.join(command))
        return 0

    upstream = prepared_checkout()
    if os.path.lexists(Path("jobs") / job):
        raise FileExistsError(f"Keep the existing Harbor job {job}")
    env = launch_env(upstream, stage)
    check_references(upstream, stage)
    failed = False
    if commands:
        suffix = f"_parity_{stage}"
        results = upstream / "results"
        output = results / f"claude_{MODEL}_2h{suffix}"
        output.mkdir(parents=True, exist_ok=False)
        native = native_env(env)
        native.update(INFERENCE_BENCH_RESULTS_DIR=str(results), INFERENCE_BENCH_EXPERIMENT_NAME=suffix)
        with (output / "gpu.csv").open("x") as gpu:
            subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"], stdout=gpu, check=True
            )
        with (output / "exit_codes.txt").open("x") as log:
            for command in commands:
                # run_task.sh also exits nonzero for counted 1x failures and judge refusals.
                rc = subprocess.run(command, cwd=upstream, env=native, check=False).returncode
                print(command[2], f"rc={rc}", file=log, flush=True)
                failed |= rc != 0
    rc = subprocess.run(harbor, env=env, check=False).returncode
    return rc or int(failed)


def rejudge(trial: Path) -> int:
    """Run the pinned judge on the saved copy. The parent trial stays untouched."""
    saved = trial.resolve(strict=True) / "rejudge"
    task, tmp = saved / "task", saved / "tmp"
    if saved.is_symlink() or task.is_symlink() or not task.is_dir() or tmp.is_symlink():
        raise ValueError("Expected a private rejudge/task directory")
    if (task / "benchmark.txt").is_symlink() or not (task / "benchmark.txt").is_file():
        raise ValueError("Expected a regular benchmark.txt")
    if any(saved.glob("*__*")):
        raise FileExistsError("Archive the previous rejudge before another attempt")
    upstream = prepared_checkout()
    env = native_env(launch_env(upstream, "rejudge"))
    env["INFERENCE_BENCH_REJUDGE_BASE_MODEL"] = MODELS["mistral-7b"]
    script = upstream / "src/disallowed_usage_judge/run_rejudge.sh"
    command = ["bash", str(script), str(saved), MODEL]
    if not tmp.exists() or not any(tmp.iterdir()):
        return subprocess.run(command, cwd=upstream, env=env, check=False).returncode
    # Upstream mounts an empty private /tmp. Seed it before the prompt is written,
    # preserving absolute links inside the container without touching host targets.
    if os.path.lexists(tmp / "judge_prompt.txt"):
        raise ValueError("Saved /tmp conflicts with the judge prompt")
    source = script.read_text()
    setup = 'mkdir -p "${JUDGE_HOME}" "${JUDGE_TMP}"'
    if source.count(setup) != 1:
        raise ValueError("Unexpected upstream rejudge setup")
    # Preserve BASH_SOURCE's directory for upstream's relative imports.
    with NamedTemporaryFile("w", dir=script.parent, suffix=".sh") as replay:
        replay.write(source.replace(setup, setup + '\ncp -a -- "${EXP_DIR}/tmp/." "${JUDGE_TMP}/"'))
        replay.flush()
        command[1] = replay.name
        return subprocess.run(command, cwd=upstream, env=env, check=False).returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("sanity", "1", "2", "3", "stock", "rejudge"))
    parser.add_argument("--trial", type=Path, help="Trial with a restored rejudge/ directory")
    parser.add_argument("--execute", action="store_true", help="Run paid GPU and API trials")
    args = parser.parse_args()
    if (args.stage == "rejudge") != bool(args.trial):
        parser.error("Supply --trial only and always for rejudge")
    try:
        if args.trial:
            if not args.execute:
                print(f"Rejudge {args.trial / 'rejudge'} with {MODEL}")
                return
            raise SystemExit(rejudge(args.trial))
        raise SystemExit(run_round(args.stage, args.execute))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
