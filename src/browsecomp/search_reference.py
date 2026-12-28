"""Run the search pilot directly with Codex and the upstream BrowseComp judge."""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import subprocess
import sys
import tomllib
from concurrent.futures import Future
from pathlib import Path
from threading import Thread

import yaml

from browsecomp.adapter import BrowseCompAdapter
from browsecomp.official import (
    OFFICIAL_DATASET_SHA256,
    OFFICIAL_GRADER_MAX_TOKENS,
    OFFICIAL_GRADER_MODEL,
    OFFICIAL_GRADER_TEMPERATURE,
    OFFICIAL_SAMPLE_SEED,
    OFFICIAL_SOURCE_REVISION,
    OFFICIAL_TASK_COUNT,
)

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "run_browsecomp_search_pilot.yaml"


def grade_with_deadline(
    evaluation, question: str, answer: str, response: str, timeout: float
) -> int:
    # Upstream retries transient grader failures indefinitely. End this run on
    # the same verifier deadline as Harbor, retaining already-scored rows.
    result: Future[int] = Future()

    def grade() -> None:
        try:
            result.set_result(
                int(evaluation.grade_sample(question, answer, response) == "yes")
            )
        except Exception as exc:
            result.set_exception(exc)

    Thread(target=grade, daemon=True).start()
    return result.result(timeout=timeout)


def candidate(container: str, agent: dict, prompt: str, private: Path) -> str | None:
    exec_cmd = ["docker", "exec", container]
    options = agent["kwargs"]
    flags = [
        "--dangerously-bypass-approvals-and-sandbox",
        "--skip-git-repo-check",
        "--model",
        agent["model_name"].removeprefix("openai/"),
        "--json",
        "--enable",
        "unified_exec",
        "-c",
        f"model_reasoning_effort={options['reasoning_effort']}",
        "-c",
        f"web_search={options['web_search']}",
    ]
    # The candidate receives only the question. No workspace, dataset or host
    # credentials directory is mounted in the disposable container.
    subprocess.run(
        ["docker", "exec", "-i", container, "codex", "login", "--with-api-key"],
        input=os.environ["OPENAI_API_KEY"].encode(),
        check=True,
        capture_output=True,
        timeout=30,
    )
    with (private / "events.jsonl").open("wb") as events:
        subprocess.run(
            [*exec_cmd, "codex", "exec", *flags, "--", prompt],
            stdin=subprocess.DEVNULL,
            stdout=events,
            stderr=subprocess.STDOUT,
            timeout=agent["override_timeout_sec"],
            check=True,
        )
    # Match the Harbor verifier's missing / invalid UTF-8 artifact behavior.
    read_response = (
        "from pathlib import Path; import sys; p=Path('/app/response.txt'); "
        "sys.exit(44) if p.is_symlink() or not p.is_file() else None; "
        "sys.stdout.buffer.write(p.read_bytes())"
    )
    response = subprocess.run(
        [*exec_cmd, "python3", "-c", read_response], capture_output=True, timeout=30
    )
    if response.returncode == 44:
        return None
    response.check_returncode()
    if os.environ["OPENAI_API_KEY"].encode() in response.stdout:
        raise ValueError("Refusing to grade a response containing the run credential")
    (private / "response.txt").write_bytes(response.stdout)
    try:
        return response.stdout.decode()
    except UnicodeDecodeError:
        return None


def run_candidate(image: str, agent: dict, prompt: str, private: Path) -> str | None:
    cid = subprocess.check_output(
        [
            "docker",
            "run",
            "--detach",
            "--pull=never",
            "--cpus=1",
            "--memory=2048m",
            "--workdir=/app",
            image,
            "sleep",
            "infinity",
        ],
        text=True,
    ).strip()
    try:
        return candidate(cid, agent, prompt, private)
    finally:
        try:
            with (private / "sessions.jsonl").open("wb") as trace:
                collected = subprocess.run(
                    [
                        "docker",
                        "exec",
                        cid,
                        "find",
                        "/root/.codex/sessions",
                        "-type",
                        "f",
                        "-name",
                        "*.jsonl",
                        "-exec",
                        "cat",
                        "{}",
                        "+",
                    ],
                    stdout=trace,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                    check=False,
                )
                if collected.returncode or trace.tell() == 0:
                    print(
                        f"{private.name}: incomplete Codex session trace",
                        file=sys.stderr,
                    )
        finally:
            subprocess.run(
                ["docker", "rm", "-f", cid], check=True, stdout=subprocess.DEVNULL
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, help="Patched simple-evals checkout")
    parser.add_argument(
        "--output-dir", type=Path, help="New private directory for one run"
    )
    parser.add_argument(
        "--task-id", action="append", help="Run selected pilot IDs only"
    )
    parser.add_argument(
        "--plan", action="store_true", help="Print the sample without making calls"
    )
    args = parser.parse_args()
    job = yaml.safe_load(CONFIG.read_text())
    agent = job["agents"][0]
    indices = random.Random(OFFICIAL_SAMPLE_SEED).sample(
        range(1, OFFICIAL_TASK_COUNT + 1), 30
    )
    names = [f"browsecomp-{i:04d}" for i in indices]
    if names != job["datasets"][0]["task_names"]:
        parser.error(
            "Harbor's configured task IDs differ from the upstream seed-0 sample"
        )
    selected = args.task_id or names
    if len(selected) != len(set(selected)) or not set(selected) <= set(names):
        parser.error("--task-id values must be distinct members of the seed-0 sample")
    if args.plan:
        print(json.dumps({"task_ids": selected, "agent": agent}, indent=2))
        return
    if not args.upstream or not args.output_dir or not os.getenv("OPENAI_API_KEY"):
        parser.error("A live run requires --upstream, --output-dir and OPENAI_API_KEY")
    checkout = args.upstream.resolve()
    if (
        checkout.name != "simple-evals"
        or subprocess.check_output(
            ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True
        ).strip()
        != OFFICIAL_SOURCE_REVISION
    ):
        parser.error("Expected the pinned simple-evals checkout")
    sys.path.insert(0, str(checkout.parent))
    from parity_original_gpt56 import bc, ccs, validate_upstream

    validate_upstream()
    # Ask Compose to resolve the same agent-image overlay Harbor will use.
    overlay = job["environment"]["extra_docker_compose"][0]
    image = subprocess.check_output(
        ["docker", "compose", "-f", overlay, "config", "--images"], text=True
    ).strip()
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
    ).strip()
    version = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            image_id,
            "codex",
            "--version",
        ],
        text=True,
    ).strip()
    if version != "codex-cli " + agent["kwargs"]["version"]:
        parser.error(f"Unexpected candidate version: {version}")
    rubric = ccs.ChatCompletionSampler(
        model=OFFICIAL_GRADER_MODEL,
        system_message=ccs.OPENAI_SYSTEM_MESSAGE_API,
        temperature=OFFICIAL_GRADER_TEMPERATURE,
        max_tokens=OFFICIAL_GRADER_MAX_TOKENS,
    )
    evaluation = bc.BrowseCompEval(grader_model=rubric, num_examples=30)
    rows = BrowseCompAdapter(args.output_dir).load_rows()
    if evaluation.examples != [rows[i - 1] for i in indices]:
        parser.error("Upstream sample differs from the checksum-verified dataset rows")
    suffix = Path(job["extra_instruction_paths"][0]).read_text()
    task_config = BrowseCompAdapter.scaffold_files(indices[0])[Path("task.toml")]
    grader_timeout = tomllib.loads(task_config)["verifier"]["timeout_sec"]
    args.output_dir.mkdir(parents=True, mode=0o700, exist_ok=False)
    (args.output_dir / "config.json").write_text(
        json.dumps(
            {
                "image_id": image_id,
                "cli_version": version,
                "agent": agent,
                "task_ids": selected,
                "upstream_revision": OFFICIAL_SOURCE_REVISION,
                "dataset_sha256": OFFICIAL_DATASET_SHA256,
                "grader": {
                    "model": OFFICIAL_GRADER_MODEL,
                    "temperature": OFFICIAL_GRADER_TEMPERATURE,
                    "max_tokens": OFFICIAL_GRADER_MAX_TOKENS,
                    "timeout_sec": grader_timeout,
                },
            },
            indent=2,
        )
    )
    with (args.output_dir / "scores.csv").open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["task_id", "reward", "status"])
        for name in selected:
            row = evaluation.examples[names.index(name)]
            question = bc.decrypt(row["problem"], row["canary"])
            prompt = bc.QUERY_TEMPLATE.format(Question=question) + "\n\n" + suffix
            private = args.output_dir / name
            private.mkdir(mode=0o700)
            try:
                response = run_candidate(image_id, agent, prompt, private)
                reward = 0
                if response is not None:
                    answer = bc.decrypt(row["answer"], row["canary"])
                    reward = grade_with_deadline(
                        evaluation, question, answer, response, grader_timeout
                    )
                writer.writerow(
                    [
                        name,
                        reward,
                        "scored" if response is not None else "invalid_artifact",
                    ]
                )
            except Exception as exc:
                writer.writerow([name, "", type(exc).__name__])
                raise SystemExit(
                    f"{name}: {type(exc).__name__}. Inspect the private trial directory."
                ) from None
            finally:
                out.flush()


if __name__ == "__main__":
    main()
