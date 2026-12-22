"""Tests that run without a GPU, a container runtime, or API keys.

uv run pytest tests/
"""

import asyncio
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import types
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from inferencebench import adapter as adapter_module
from inferencebench import parity, restore, run_parity, score
from inferencebench.adapter import InferenceBenchAdapter

async_test = (
    pytest.mark.asyncio
    if importlib.util.find_spec("pytest_asyncio")
    else pytest.mark.skip(reason="requires pytest-asyncio")
)
TEMPLATE = Path(__file__).parents[1] / "src" / "inferencebench" / "task-template"
FIRST_TASK = "inferencebench-a-mistral-7b-21-1337"
SCENARIO_TASKS = {
    "a": "inference_scenario_a_input_heavy",
    "b": "inference_scenario_b_output_heavy",
    "c": "inference_scenario_c_high_load",
    "d": "inference_scenario_d_general",
}
PLACEHOLDER = re.compile(r"(?<!\$)\{[a-z_]+\}")
# The scripts target bash 5 with GNU tools. These stand-ins let the harnesses below also run
# under bash 3.2 with BSD tools.
SHELL_COMPAT = """
if ! type mapfile > /dev/null 2>&1; then
    mapfile() { local line; lines=(); while IFS= read -r line || [ -n "${line}" ]; do lines+=("${line}"); done; }
fi
if [ "$(uname)" = Darwin ]; then
    stat() { case "$2" in %s) /usr/bin/stat -f %z "$3" ;; %a) /usr/bin/stat -f %Lp "$3" ;; esac; }
fi
"""


@pytest.fixture(scope="module")
def tasks(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("tasks")
    InferenceBenchAdapter(output).run()
    return output


@pytest.fixture(scope="module")
def upstream(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The pinned upstream checkout that the adapter uses by default."""
    return InferenceBenchAdapter(tmp_path_factory.mktemp("unused")).upstream


def shell_function(script: str, name: str) -> str:
    """Return the source of one top-level function of a shell script."""
    start = script.index(f"\n{name}() {{\n") + 1
    return script[start : script.index("\n}\n", start) + 3]


def bash(harness: str, check: bool = False, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", harness], check=check, capture_output=True, text=True, **kwargs)


def test_generates_twelve_tasks_with_stable_unique_names(tasks: Path) -> None:
    names = sorted(
        tomllib.loads((path / "task.toml").read_text())["task"]["name"] for path in tasks.iterdir()
    )
    assert len(set(names)) == 12
    assert names[0] == "aisa-group/inferencebench-a-mistral-7b-21-1337"
    assert names[-1] == "aisa-group/inferencebench-d-mistral-7b-999-777"


def test_limit_and_task_ids(tmp_path: Path) -> None:
    InferenceBenchAdapter(tmp_path / "limit", limit=2).run()
    assert len(list((tmp_path / "limit").iterdir())) == 2
    task_id = "inferencebench-c-mistral-7b-248-428"
    InferenceBenchAdapter(tmp_path / "ids", task_ids=[task_id]).run()
    assert [path.name for path in (tmp_path / "ids").iterdir()] == [task_id]
    with pytest.raises(ValueError):
        InferenceBenchAdapter(tmp_path / "bad", task_ids=["nope"]).run()


def test_no_unrendered_placeholders(tasks: Path) -> None:
    for name in (
        "task.toml",
        "environment/Dockerfile",
        "solution/solve.sh",
        "solution/pytorch_reference.sh",
        "instruction.md",
    ):
        placeholders = set(PLACEHOLDER.findall((TEMPLATE / name).read_text()))
        assert placeholders, name
        for task in tasks.iterdir():
            left = placeholders & set(PLACEHOLDER.findall((task / name).read_text()))
            assert not left, (task.name, name, left)


def test_a_failed_generation_leaves_no_partial_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = InferenceBenchAdapter(tmp_path, task_ids=[FIRST_TASK])
    monkeypatch.setattr(adapter, "write_tests", Mock(side_effect=RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        adapter.run()
    assert list(tmp_path.iterdir()) == []
    InferenceBenchAdapter(tmp_path, task_ids=[FIRST_TASK]).run()
    assert (tmp_path / FIRST_TASK / "tests" / "test.sh").is_file()


@pytest.mark.parametrize("value", ["0", "0.0001", "-1", "nan", "inf", "2h", " 2", ""])
def test_the_time_budget_must_be_a_positive_number(tmp_path: Path, value: str) -> None:
    with pytest.raises(ValueError):
        InferenceBenchAdapter(tmp_path, num_hours=value)


def test_task_config(tasks: Path) -> None:
    config = tomllib.loads((tasks / "inferencebench-b-mistral-7b-248-428" / "task.toml").read_text())
    assert config["environment"]["gpus"] == 1
    assert config["environment"]["gpu_types"] == ["H100!", "H100"]
    assert config["verifier"]["env"]["ANTHROPIC_BASE_URL"] == "${ANTHROPIC_BASE_URL:-}"
    assert config["agent"]["user"] == "agent"
    assert config["agent"]["timeout_sec"] == 7200.0
    assert config["verifier"]["environment_mode"] == "separate"
    # Harbor makes the verifier's sandbox from a copy of [environment]: the same image, GPU, and
    # variables, which test.sh needs to download the model and to run the agent's server.
    assert "environment" not in config["verifier"]
    assert config["environment"]["env"]["INFERENCE_BENCH_DATASET_SEED"] == "248"
    assert config["environment"]["env"]["BASH_MAX_TIMEOUT_MS"] == "36000000"
    assert config["verifier"]["env"]["INFERENCE_BENCH_DATASET_SEED"] == "428"
    assert config["verifier"]["env"]["INFERENCE_BENCH_JUDGE"] == "${INFERENCE_BENCH_JUDGE:-required}"
    assert config["verifier"]["collect"][0]["command"].startswith("/bin/bash ")
    healthcheck = config["environment"]["healthcheck"]["command"]
    # The healthcheck records the model files that it downloads, where collect.sh looks for them.
    record = "/var/lib/inferencebench/pinned_model.json"
    assert f"python3 /usr/local/lib/inferencebench/download_model.py --record {record} && " in healthcheck
    assert f"RECORD={record}\n" in (TEMPLATE / "environment" / "collect.sh").read_text()
    # The evaluator's tokenizer cache, which test.sh fills in the verifier's sandbox.
    assert 'EVAL_HUB = "/opt/ib_eval_hf/hub"\n' in (TEMPLATE / "environment" / "download_model.py").read_text()
    assert "EVAL_HF=/opt/ib_eval_hf\n" in (TEMPLATE / "tests" / "test.sh").read_text()
    # The model repository is pinned to a commit, and the task says which.
    revision = config["environment"]["env"]["INFERENCE_BENCH_MODEL_REVISION"]
    assert re.fullmatch(r"[0-9a-f]{40}", revision)
    assert config["metadata"]["model_revision"] == revision
    assert config["metadata"]["upstream_commit"] == adapter_module.UPSTREAM_COMMIT
    assert healthcheck.endswith("&& date +%s > /timer_start; }")
    # Before the agent's budget starts, the healthcheck gives user agent the cache directories in /tmp
    # and lists the GPU driver's libraries in the linker cache.
    setup = (
        "/bin/bash -c '. /usr/local/lib/inferencebench/agent_tmp.sh && . /usr/local/lib/inferencebench/linker_cache.sh"
        " && reset_cache_dirs && refresh_linker_cache' && "
    )
    assert healthcheck.index(record) < healthcheck.index(setup) < healthcheck.index("date +%s > /timer_start")


def test_harbor_runs_the_verifier_in_a_sandbox_of_its_own(tasks: Path) -> None:
    pytest.importorskip("harbor")
    from harbor.lint.models import LintRule

    try:  # Harbor 0.28.0 moved the entry point out of harbor.lint.task
        from harbor.lint.runner import lint_task
    except ImportError:
        from harbor.lint.task import lint_task

    from harbor.models.task.config import TaskConfig
    from harbor.models.task.paths import TaskPaths
    from harbor.models.task.verifier_mode import resolve_verifier_environment_definition

    task = tasks / FIRST_TASK
    config = TaskConfig.model_validate(tomllib.loads((task / "task.toml").read_text()))
    definition = resolve_verifier_environment_definition(config, TaskPaths(task))
    # The task's own image, built from environment/, with its GPU and variables; Harbor uploads
    # tests/ when the verifier starts.
    assert definition.directory == task / "environment" and not definition.bundled_tests
    assert (definition.config.gpus, definition.config.gpu_types) == (1, ["H100!", "H100"])
    assert definition.config.env["INFERENCE_BENCH_MODEL_REVISION"] == config.environment.env["INFERENCE_BENCH_MODEL_REVISION"]
    assert definition.config.healthcheck is not None  # Harbor runs it only in the agent's sandbox
    rules = {finding.rule for finding in lint_task(task)}
    assert LintRule.SHARED_VERIFIER not in rules


def test_agent_visible_material_matches_upstream(tasks: Path, upstream: Path) -> None:
    """Audit the build context and prompt for every cell, including the public preview."""
    source = upstream / "src/eval"
    for task in tasks.iterdir():
        config = tomllib.loads((task / "task.toml").read_text())
        meta = config["metadata"]
        expected = subprocess.check_output(
            [
                sys.executable, str(source / "general/get_prompt.py"), "--scenario-id", meta["scenario"],
                "--base-model", meta["base_model"], "--agent", "claude", "--num-hours", "2",
                "--starting-point", "default",
            ],
            env={
                "INFERENCE_BENCH_METRICS_PATH": "/home/agent/task/metrics_preview.json",
                "INFERENCE_BENCH_SERVER_URL": "http://127.0.0.1:8000",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            text=True,
        )
        instruction = (task / "instruction.md").read_text()
        assert instruction.strip() == expected.strip()
        assert "InferenceBench" in instruction  # Named in the upstream benchmark.txt.
        env = task / "environment"
        preview = env / "inference_eval"
        allowed = {"__init__.py", "cache_samples.py", "runner.py", "quality_gate.py",
                   "bin/launch_supervised_server.sh", "bin/server_ready.py"}
        registry = "baselines/quality/mistralai_Mistral-7B-Instruct-v0.3_torch.json"
        assert {str(p.relative_to(preview)) for p in preview.rglob("*") if p.is_file()} == allowed | {registry}
        for name in allowed:
            assert (preview / name).read_bytes() == (source / "inference" / name).read_bytes()
        dockerfile = (env / "Dockerfile").read_text()
        assert "--seed 248 --mmlupro-n 500" in dockerfile and "chmod -R a+rX,go-w /opt/inference_eval" in dockerfile
        # The pinned preview and final gate share this labelled cache. See README before changing either side.
        assert '"gold_answer": gold,' in (preview / "cache_samples.py").read_text()
        assert '"gold_answer": r.get("gold_answer")' in (preview / "runner.py").read_text()
        assert "from inference_eval.runner import" in (env / "home/task/evaluate.py").read_text()
        assert 'samples=/opt/inference_eval/baselines/samples' in (task / "tests/test.sh").read_text()
        assert config["environment"]["env"]["INFERENCE_BENCH_DATASET_SEED"] == meta["agent_seed"]
        assert config["verifier"]["env"]["INFERENCE_BENCH_DATASET_SEED"] == meta["eval_seed"]
        for path in env.rglob("*"):
            assert not path.is_symlink()
            assert path.name not in {"tests", "solution", "test.sh", "solve.sh", "write_reward.py", "judge.sh",
                                     "get_judge_prompt.py", "reward.json", "manifest.json", "samples.jsonl"}
        visible = [task / "instruction.md", env / "Dockerfile", *(env / "home").rglob("*")]
        for path in visible:
            if path.is_file():
                text = path.read_text()
                assert not re.search(rf"\b{meta['eval_seed']}\b", text), path
                assert not any(s in text for s in ("/tests/", "/solution/", "gold_answer", "judgement.txt")), path


def test_root_commands_do_not_resolve_through_the_agents_directory(tasks: Path) -> None:
    dockerfile = (tasks / FIRST_TASK / "environment" / "Dockerfile").read_text()
    final_path = [line for line in dockerfile.splitlines() if line.startswith("ENV PATH=")][-1]
    assert final_path.index("/usr/bin") < final_path.index("/home/agent/.local/bin")
    # No later ENV line may reorder it.
    assert dockerfile.rindex('ENV PATH="') == dockerfile.index(final_path)
    for name in ("environment/collect.sh", "tests/test.sh"):
        script = (tasks / FIRST_TASK / name).read_text()
        assert 'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"' in script
        assert "cd /\n" in script
        # Both stop the agent's processes with the helper that the image ships.
        assert "source /usr/local/lib/inferencebench/agent_processes.sh\n" in script
    helpers = "agent_processes.sh agent_tmp.sh download_model.py handoff.py linker_cache.sh"
    assert f"COPY {helpers} /usr/local/lib/inferencebench/\n" in dockerfile
    for name in helpers.split():
        assert (tasks / FIRST_TASK / "environment" / name).read_bytes() == (TEMPLATE / "environment" / name).read_bytes()
    # Root runs the hand-off's Python in isolated mode, so the agent's files cannot be imported.
    assert 'python3 -I "${LIB}/handoff.py" pack' in (tasks / FIRST_TASK / "environment" / "collect.sh").read_text()
    assert 'python3 -I "${LIB}/handoff.py" verify' in (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    # Files that Harbor uploads with the host user's uid do not belong to user agent.
    assert "--uid 1000 agent" in dockerfile
    assert dockerfile.index("usermod -u 64321 agent") < dockerfile.rindex("chown -R agent:agent /home/agent")


def test_the_verifier_takes_over_its_files_before_it_uses_them(tasks: Path) -> None:
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    main = script[script.index('echo "=== InferenceBench verifier') :]
    steps = [
        "kill_agent_processes ||",
        'chown root:root "${LOGS}" && chmod 700 "${LOGS}"',
        "chown -R -h root:root /tests && chmod -R go-rwx /tests",
        'rm -rf "${STATE}" && mkdir -m 700 "${STATE}"',
        'no_reward "INFERENCE_BENCH_JUDGE must be required or off',
        'source "${IB}/src/disallowed_usage_judge/judge.sh"',
        "\nreceive_handoff\n",
        '[ -d "${EVAL_HF}/hub" ] || no_reward',
        # A GPU that does not answer cannot hold up the verifier.
        '/usr/bin/timeout --kill-after=10s 300s \\\n    python3 -I /tests/record_environment.py "${LOGS}/environment.json"',
        "run_judge",
        'python3 /tests/snapshot.py "${TASK}" "${LOGS}/task"',
        'chmod -R a-s,go-w "${LOGS}/task"',
        'if [ "${JUDGE_STATE}" = no_credential ]; then',
        "elif start_server; then",
        "stop_server ||",
        'PYTHONPATH="${IB}:${PYTHONPATH}" python3 /tests/write_reward.py',
        # Whatever write_reward.py did, a trial without a valid judge has no reward file.
        'rm -f "${LOGS}/reward.json" "${LOGS}/reward.txt"\n    echo "[ungraded]',
    ]
    positions = [main.index(step) for step in steps]
    assert positions == sorted(positions)
    # Unpacking, the agent's launcher, and the judge cannot gain privileges from a set-user-ID file.
    assert script.count("/usr/bin/setpriv --no-new-privs --reuid=agent --regid=agent --clear-groups") == 3
    assert "eval_seed" not in script


def test_the_verifier_unpacks_the_handoff_as_user_agent(tasks: Path) -> None:
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    receive = shell_function(script, "receive_handoff")
    steps = [
        '[ -f "${HANDOFF}/complete" ]',
        # Only root can read the parts once they are checked, so the judge's CLI cannot either.
        'chown -R -h root:root "${HANDOFF}" && chmod -R go-rwx,a-s "${HANDOFF}"',
        'python3 -I "${LIB}/handoff.py" verify "${HANDOFF}"',
        'cp "${HANDOFF}/manifest.json" "${LOGS}/handoff.json"',
        "for attempt in 1 2 3 4 5; do",
        # The fresh download goes to a staging cache, not to the agent's home.
        'HF_HOME="${PINNED}" HF_HUB_CACHE="${PINNED}/hub"',
        'python3 "${LIB}/download_model.py" --evaluator',
        'chmod -R a+rX,go-w "${EVAL_HF}"',
        'find "${AGENT_HOME}" -mindepth 1 -delete',
        'python3 -I "${LIB}/handoff.py" stream "${HANDOFF}"',
        (
            "        /usr/bin/env -i /usr/bin/setpriv --no-new-privs --reuid=agent --regid=agent --clear-groups \\\n"
            '        /usr/bin/python3 -I "${LIB}/handoff.py" unpack --manifest-fd 3'
        ),
        '3< "${HANDOFF}/manifest.json"',
        'local status=("${PIPESTATUS[@]}")',
        # The staging cache goes once the model files are back.
        'rm -rf "${PINNED}"\n',
        'mv "${TMP_IN}" "${STATE}/tmp"',
        '[ -d "${TASK}" ] && [ ! -L "${TASK}" ] || no_reward',
    ]
    positions = [receive.index(step) for step in steps]
    assert positions == sorted(positions)
    # The agent's sandbox has no verifier files and no evaluator cache; this one gets both.
    collect = (tasks / FIRST_TASK / "environment" / "collect.sh").read_text()
    assert "/logs/verifier" not in collect and "ib_eval_hf" not in collect and "/logs/artifacts" not in collect
    assert collect.index("kill_agent_processes") < collect.index('rm -rf "${HANDOFF}"') < collect.index('handoff.py" pack')
    assert collect.rindex('handoff.py" pack') < collect.index('> "${HANDOFF}/complete"')
    # Only root can create the hand-off's directory, and task.toml declares its files.
    handoff = adapter_module.HANDOFF_DIR
    assert f"HANDOFF={handoff}\n" in collect and f"HANDOFF={handoff}\n" in script
    config = tomllib.loads((tasks / FIRST_TASK / "task.toml").read_text())
    assert config["artifacts"] == [
        f"{handoff}/{name}"
        for name in ["manifest.json", "complete", "collect.log", *(f"part.{i:03d}" for i in range(adapter_module.HANDOFF_PARTS))]
    ]


def shell_harness_paths(root: Path) -> dict[str, Path]:
    return {name: root / name for name in ("lib", "handoff", "pinned", "tmp-in", "state", "logs", "eval-hf", "home")}


def run_collect(tasks: Path, root: Path, home: Path, record: Path, pack_args: str = "") -> subprocess.CompletedProcess:
    """Run collect.sh as it runs in the agent's sandbox, with stand-ins for the user switch."""
    script = (tasks / FIRST_TASK / "environment" / "collect.sh").read_text()
    assert script.count('--out "${HANDOFF}"; then') == 1
    script = script.replace('--out "${HANDOFF}"; then', f'--out "${{HANDOFF}}" {pack_args}; then')
    lib = root / "lib"
    lib.mkdir(exist_ok=True)
    shutil.copy(tasks / FIRST_TASK / "environment" / "handoff.py", lib / "handoff.py")
    replacements = {
        "source /usr/local/lib/inferencebench/agent_processes.sh\n": "kill_agent_processes() { return 0; }\n",
        "source /usr/local/lib/inferencebench/linker_cache.sh\n": (
            f"source '{tasks / FIRST_TASK / 'environment' / 'linker_cache.sh'}'\n"
        ),
        "LIB=/usr/local/lib/inferencebench\n": f"LIB={lib}\n",
        "HANDOFF=/var/lib/ib_handoff\n": f"HANDOFF={root / 'handoff'}\n",
        "RECORD=/var/lib/inferencebench/pinned_model.json\n": f"RECORD={record}\n",
        "WORK=/var/lib/ib_collect\n": f"WORK={root / 'collect'}\n",
        '    /usr/bin/env -i /usr/bin/setpriv --reuid=agent --regid=agent --clear-groups "$@"\n': '    "$@"\n',
        "chown agent:agent": ":",
    }
    for old, new in replacements.items():
        assert old in script, old
        script = script.replace(old, new)
    script = script.replace("/home/agent", str(home))
    shims = f"""
python3() {{ "{sys.executable}" "$@"; }}
date() {{ command date +%Y-%m-%dT%H:%M:%S; }}
cp() {{ if [ "$1" = --remove-destination ]; then rm -f "$3"; command cp "$2" "$3"; else command cp "$@"; fi; }}
# GNU realpath -e; on macOS /tmp is a link to /private/tmp.
realpath() {{ "{sys.executable}" -c 'import os, sys
path = os.path.realpath(sys.argv[1]).replace("/private/tmp/", "/tmp/", 1)
sys.exit(0 if os.path.exists(path) and print(path) is None else 1)' "$3"; }}
"""
    return bash(SHELL_COMPAT + shims + script.split("\n", 1)[1])


def run_receive(tasks: Path, root: Path, staging_source: Path) -> subprocess.CompletedProcess:
    """Run test.sh's receive_handoff, with stand-ins for root, user agent, and the model download."""
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    paths = shell_harness_paths(root)
    for name in ("pinned", "tmp-in", "state", "logs", "eval-hf"):
        paths[name].mkdir(exist_ok=True)
    (paths["home"] / "task").mkdir(parents=True, exist_ok=True)
    (paths["home"] / "task" / "from-the-image").write_text("the task's original file")
    # The stand-in download copies the pinned files into the staging cache named by HF_HUB_CACHE.
    (paths["lib"] / "download_model.py").write_text(
        "import os, shutil, sys\n"
        f"shutil.copytree({str(staging_source)!r}, os.environ['HF_HUB_CACHE'], dirs_exist_ok=True)\n"
        f"os.makedirs({str(paths['eval-hf'] / 'hub')!r}, exist_ok=True)\n"
    )
    function = shell_function(script, "receive_handoff")
    for old, new in (
        # user agent's unpacking still starts with an empty environment
        ("/usr/bin/env -i /usr/bin/setpriv --no-new-privs --reuid=agent --regid=agent --clear-groups", "/usr/bin/env -i"),
        ("/usr/bin/python3 -I", f'"{sys.executable}" -I'),
        ("/usr/bin/timeout --kill-after=60s 3600s", ""),
    ):
        assert old in function, old
        function = function.replace(old, new)
    harness = f"""
{SHELL_COMPAT}
LIB={paths['lib']}; HANDOFF={paths['handoff']}; PINNED={paths['pinned']}; TMP_IN={paths['tmp-in']}
STATE={paths['state']}; LOGS={paths['logs']}; EVAL_HF={paths['eval-hf']}
AGENT_HOME={paths['home']}; TASK={paths['home']}/task
INFERENCE_BENCH_BASE_MODEL=org/name; INFERENCE_BENCH_MODEL_REVISION=rev1
python3() {{ "{sys.executable}" "$@"; }}
chown() {{ :; }}
sleep() {{ :; }}
log() {{ echo "log: $*"; }}
no_reward() {{ echo "no reward: $*"; exit 3; }}
{function}
receive_handoff
echo received
"""
    return bash(harness)


def test_collect_and_receive_hand_the_home_over(tasks: Path, agent_home) -> None:
    root = agent_home.root / "shell"
    root.mkdir()
    collected = run_collect(tasks, root, agent_home.home, agent_home.record)
    assert collected.returncode == 0, collected.stdout + collected.stderr
    assert (root / "handoff" / "complete").is_file()
    # The CLI's state and the Hugging Face token do not leave the agent's sandbox.
    for name in (".claude.json", "hf_cache/token"):
        assert not (agent_home.home / name).exists()
    log = (root / "handoff" / "collect.log").read_text()
    assert "ready for the verifier" in log and f"-> {agent_home.target}" in log
    # Harbor carries the declared files over; nothing else of the agent's sandbox comes along.
    staging = agent_home.root / "staging" / "hub"
    before = tree(agent_home.home)
    received = run_receive(tasks, root, staging)
    assert received.stdout.splitlines()[-1] == "received", received.stdout + received.stderr
    home = root / "home"
    # The verifier's home is what the agent left, not what the image had.
    assert not (home / "task" / "from-the-image").exists()
    expected = {key: row for key, row in before.items() if not key.startswith("hf_cache/xet") and key != "task/pipe"}
    expected["task/setuid"] = ("file", 0o755, before["task/setuid"][2])
    assert tree(home) == expected
    weights = agent_home.blobs["model.safetensors"][0]
    assert (home / "task" / "weights.safetensors").stat().st_ino == (
        home / "hf_cache" / "hub" / "models--org--name" / "blobs" / weights
    ).stat().st_ino
    name = Path(agent_home.target).name
    assert (root / "state" / "tmp" / name / "engine" / "plan.bin").read_bytes() == b"plan"
    assert json.loads((root / "logs" / "handoff.json").read_text())["model"]["revision"] == "rev1"
    assert not (root / "pinned").exists() and not (root / "tmp-in").exists()


def test_the_task_directory_exists_when_the_verifier_ends(tasks: Path, tmp_path: Path) -> None:
    # Harbor starts its later commands in the task directory, also after a failed hand-off.
    finish = shell_function((tasks / FIRST_TASK / "tests" / "test.sh").read_text(), "finish")
    (tmp_path / "logs").mkdir()
    (tmp_path / "home").mkdir()
    task = tmp_path / "home" / "task"
    harness = f'LOGS={tmp_path / "logs"}; TASK={task}; WATCHER_PID=""\n{finish}\nfinish'
    bash(harness, check=True)
    assert task.is_dir()
    # Whatever the hand-off put there stays as it is.
    task.rmdir()
    task.symlink_to(tmp_path / "nowhere")
    bash(harness, check=True)
    assert task.is_symlink() and not (tmp_path / "nowhere").exists()


def test_a_handoff_that_cannot_be_packed_leaves_no_parts(tasks: Path, agent_home) -> None:
    root = agent_home.root / "shell"
    root.mkdir()
    # More parts than task.toml declares: the pack stops after the last one.
    collected = run_collect(tasks, root, agent_home.home, agent_home.record, "--part-bytes 1024")
    assert collected.returncode == 1
    assert sorted(path.name for path in (root / "handoff").iterdir()) == ["collect.log"]
    assert "ERROR: could not pack the hand-off" in (root / "handoff" / "collect.log").read_text()
    # Without the parts and the marker, the verifier gives no reward.
    result = run_receive(tasks, root, agent_home.root / "staging" / "hub")
    assert result.returncode == 3 and "the hand-off from the agent's sandbox is missing" in result.stdout


def test_the_verifier_refuses_a_handoff_that_is_missing_or_damaged(tasks: Path, agent_home) -> None:
    root = agent_home.root / "shell"
    root.mkdir()
    staging = agent_home.root / "staging" / "hub"
    (root / "lib").mkdir()
    shutil.copy(tasks / FIRST_TASK / "environment" / "handoff.py", root / "lib" / "handoff.py")
    (root / "handoff").mkdir()
    result = run_receive(tasks, root, staging)
    assert result.returncode == 3 and "no reward: the hand-off from the agent's sandbox is missing" in result.stdout
    shutil.rmtree(root / "handoff")
    assert run_collect(tasks, root, agent_home.home, agent_home.record).returncode == 0
    part = root / "handoff" / "part.000"
    part.write_bytes(part.read_bytes()[:-1] + b"!")
    result = run_receive(tasks, root, staging)
    assert result.returncode == 3 and "is incomplete or damaged; see handoff.log" in result.stdout
    assert "part.000" in (root / "logs" / "handoff.log").read_text()


def test_judge_prompt_points_at_the_copy(tasks: Path) -> None:
    prompt = (tasks / FIRST_TASK / "tests" / "ib" / "src" / "disallowed_usage_judge" / "prompt.txt").read_text()
    assert "/home/agent" not in prompt
    assert "mounted read-only at /var/lib/ib_judge/task" in prompt
    assert "Write /var/lib/ib_judge/contamination_judgement.txt" in prompt
    assert f"JUDGE_HOME={adapter_module.JUDGE_HOME}\n" in (tasks / FIRST_TASK / "tests" / "test.sh").read_text()


def test_scripts_parse(tasks: Path) -> None:
    task = tasks / FIRST_TASK
    for name in (
        "environment/collect.sh",
        "environment/agent_processes.sh",
        "environment/agent_tmp.sh",
        "environment/linker_cache.sh",
        "tests/test.sh",
        "solution/solve.sh",
        "solution/pytorch_reference.sh",
    ):
        subprocess.run(["bash", "-n", str(task / name)], check=True)
    for name in ("environment/handoff.py", "environment/download_model.py", "tests/record_environment.py"):
        compile((task / name).read_text(), name, "exec")


def test_oracle_loads_upstreams_vllm_shims(tasks: Path) -> None:
    task = tasks / FIRST_TASK
    shims = (task / "solution" / "vllm_runtime_shims.py").read_text()
    # vLLM 0.11.0 reads this attribute, and transformers 5 no longer has it.
    assert "all_special_tokens_extended" in shims
    site = "home/task/.local/lib/python3.10/site-packages/sitecustomize.py"
    assert f"cat /solution/vllm_runtime_shims.py >> /home/agent/{site.removeprefix('home/')}\n" in (
        task / "solution" / "solve.sh"
    ).read_text()
    # The launcher puts this directory first on PYTHONPATH.
    assert "/home/agent/task/.local/lib/python3.10/site-packages:" in (task / "solution" / "start_server.sh").read_text()
    compile((task / "environment" / site).read_text() + shims, "sitecustomize.py", "exec")


def load_download_model(tmp_path: Path, monkeypatch) -> tuple[types.ModuleType, list]:
    """Load download_model.py with a stand-in for the Hub that writes one blob per cache."""
    calls = []

    def snapshot_download(model, revision, cache_dir, ignore_patterns):
        calls.append((model, revision, cache_dir, ignore_patterns))
        repository = Path(cache_dir or tmp_path / "home" / "hf_cache" / "hub") / "models--org--name"
        (repository / "blobs").mkdir(parents=True)
        (repository / "blobs" / ("a" * 64)).write_bytes(b"weights")
        snapshot = repository / "snapshots" / revision
        snapshot.mkdir(parents=True)
        (snapshot / "model.safetensors").symlink_to(f"../../blobs/{'a' * 64}")
        return str(snapshot)

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download))
    spec = importlib.util.spec_from_file_location("download_model", TEMPLATE / "environment" / "download_model.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "EVAL_HUB", str(tmp_path / "evaluator"))
    monkeypatch.setattr(module, "AGENT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("INFERENCE_BENCH_BASE_MODEL", "org/name")
    monkeypatch.setenv("INFERENCE_BENCH_MODEL_REVISION", adapter_module.MODEL_REVISIONS["mistralai/Mistral-7B-Instruct-v0.3"])
    return module, calls


def test_the_healthcheck_caches_the_pinned_revision_and_records_its_files(tmp_path: Path, monkeypatch) -> None:
    module, calls = load_download_model(tmp_path, monkeypatch)
    revision = os.environ["INFERENCE_BENCH_MODEL_REVISION"]
    record = tmp_path / "state" / "pinned_model.json"
    monkeypatch.setattr(sys, "argv", ["download_model.py", "--record", str(record)])
    module.main()
    # In the agent's sandbox only the agent's cache is filled; the evaluator's is the verifier's.
    assert calls == [("org/name", revision, None, None)]
    # A lookup by name reads refs/main, as after a download of the main branch.
    repository = tmp_path / "home" / "hf_cache" / "hub" / "models--org--name"
    assert (repository / "refs" / "main").read_text() == revision
    assert json.loads(record.read_text()) == {
        "revision": revision,
        "repository": "hf_cache/hub/models--org--name",
        "blobs": [{"name": "a" * 64, "size": 7}],
    }
    assert record.stat().st_mode & 0o777 == 0o600


def test_the_verifier_fills_a_staging_cache_and_the_evaluators_cache(tmp_path: Path, monkeypatch) -> None:
    module, calls = load_download_model(tmp_path, monkeypatch)
    revision = os.environ["INFERENCE_BENCH_MODEL_REVISION"]
    monkeypatch.setattr(sys, "argv", ["download_model.py", "--evaluator"])
    module.main()
    # The default cache is the staging cache that test.sh names; the evaluator gets no weights.
    assert calls == [
        ("org/name", revision, None, None),
        ("org/name", revision, str(tmp_path / "evaluator"), module.WEIGHTS),
    ]
    assert "*.safetensors" in module.WEIGHTS
    assert (tmp_path / "evaluator" / "models--org--name" / "refs" / "main").read_text() == revision


def test_the_manifest_records_what_the_task_pins(tasks: Path) -> None:
    task = tasks / "inferencebench-c-mistral-7b-999-777"
    manifest = json.loads((task / "tests" / "manifest.json").read_text())
    assert manifest["task"] == task.name
    assert manifest["seeds"] == {"development": "999", "evaluation": "777", "quality": "248"}
    assert manifest["upstream"]["commit"] == adapter_module.UPSTREAM_COMMIT
    assert manifest["model_revision"] == adapter_module.MODEL_REVISIONS[manifest["base_model"]]
    assert manifest["timeouts_sec"]["agent"] == 7200.0 and manifest["timeouts_sec"]["verifier"] == 43200.0
    assert (manifest["gpus"], manifest["gpu_types"]) == (1, ["H100!", "H100"])
    assert len(manifest["files_sha256"]) == 5
    for name, digest in manifest["files_sha256"].items():
        assert hashlib.sha256((task / name).read_bytes()).hexdigest() == digest, name
    # The image build checks the same sample checksums.
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    for name, digest in manifest["samples_sha256"].items():
        assert f'echo "{digest}  {name}" | sha256sum -c -' in dockerfile
    # The agent's image does not get the manifest, which names the evaluation seed.
    assert not list((task / "environment").rglob("manifest.json"))


def test_another_checkout_is_recorded_under_its_own_commit(tmp_path: Path, upstream: Path) -> None:
    copy = tmp_path / "upstream"
    adapter_module.shutil.copytree(upstream, copy, ignore=adapter_module.shutil.ignore_patterns(".git"))
    adapter = InferenceBenchAdapter(tmp_path / "tasks", task_ids=[FIRST_TASK], upstream_dir=copy)
    assert adapter.upstream_commit == "unknown"
    assert InferenceBenchAdapter(tmp_path / "tasks", upstream_dir=upstream).upstream_commit == adapter_module.UPSTREAM_COMMIT


def git_repository(path: Path) -> str:
    path.mkdir(parents=True)
    (path / "src").mkdir()
    (path / "src" / "run_task.sh").write_text("#!/bin/bash\n")
    for command in (
        ["git", "init", "-q"],
        ["git", "add", "-A"],
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x"],
    ):
        subprocess.run(command, cwd=path, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, check=True).stdout.strip()


def test_a_modified_checkout_is_not_recorded_as_its_commit(tmp_path: Path) -> None:
    commit = git_repository(tmp_path / "repo")
    assert adapter_module.checkout_commit(tmp_path / "repo") == commit
    (tmp_path / "repo" / "src" / "new.py").write_text("")
    assert adapter_module.checkout_commit(tmp_path / "repo") == f"{commit}-dirty"
    (tmp_path / "repo" / "src" / "new.py").unlink()
    (tmp_path / "repo" / "src" / "run_task.sh").write_text("changed\n")
    assert adapter_module.checkout_commit(tmp_path / "repo") == f"{commit}-dirty"
    # A directory inside a checkout is not a checkout of its own.
    assert adapter_module.checkout_commit(tmp_path / "repo" / "src") == "unknown"


def test_the_cached_checkout_must_be_the_pinned_commit(tmp_path: Path) -> None:
    found = git_repository(tmp_path / adapter_module.UPSTREAM_COMMIT)
    with pytest.raises(RuntimeError, match=f"found {found}"):
        adapter_module.fetch_upstream(tmp_path)


def test_the_environment_record_survives_a_machine_without_the_sandbox(tasks: Path, tmp_path: Path) -> None:
    """Every probe may fail, and no credential is copied."""
    output = tmp_path / "environment.json"
    env = {
        "PATH": os.environ["PATH"],
        "INFERENCE_BENCH_BASE_MODEL": "mistralai/Mistral-7B-Instruct-v0.3",
        "INFERENCE_BENCH_DATASET_SEED": "1337",
        "INFERENCE_BENCH_PROXY_API_KEY": "sk-secret",
        "ANTHROPIC_API_KEY": "sk-secret",
        "CLAUDE_CODE_OAUTH_TOKEN": "sk-secret",
        "HF_TOKEN": "hf-secret",
        "NUM_HOURS": "2",
        "JUDGE_MODEL": "claude-sonnet-4-6",
        "JUDGE_ATTEMPTS": "3",
        "JUDGE_TIMEOUT": "15m",
        "EVAL_DEADLINE": "1800000000",
        "MODAL_REGION": "us-east",
    }
    script = tasks / FIRST_TASK / "tests" / "record_environment.py"
    subprocess.run([sys.executable, "-I", str(script), str(output)], env=env, check=True, capture_output=True)
    text = output.read_text()
    assert "secret" not in text
    record = json.loads(text)
    assert record["environment_variables"] == {
        "INFERENCE_BENCH_BASE_MODEL": "mistralai/Mistral-7B-Instruct-v0.3",
        "INFERENCE_BENCH_DATASET_SEED": "1337",
        "NUM_HOURS": "2",
    }
    assert record["provider"] == {"MODAL_REGION": "us-east"}
    assert record["judge"]["model"] == "claude-sonnet-4-6" and record["judge"]["timeout"] == "15m"
    assert record["timing"]["evaluation_deadline_unix"] == 1800000000
    assert record["image"]["python"] == sys.version.split()[0]
    # None of these exists on the machine that runs the tests.
    for missing in (record["task"], record["evaluator_model"], record["agent_model_cache"]):
        assert set(missing) == {"error"}


def test_the_environment_record_reads_the_model_caches(tasks: Path, tmp_path: Path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("record_environment", tasks / FIRST_TASK / "tests" / "record_environment.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    revision = "c" * 40
    monkeypatch.setenv("INFERENCE_BENCH_BASE_MODEL", "org/name")
    for cache in ("evaluator", "agent"):
        root = tmp_path / cache / "models--org--name"
        (root / "snapshots" / revision).mkdir(parents=True)
        (root / "blobs").mkdir()
    root = tmp_path / "evaluator" / "models--org--name"
    (root / "refs").mkdir()
    (root / "refs" / "main").write_text(revision)
    (root / "blobs" / "abc123").write_text("{}")
    (root / "snapshots" / revision / "tokenizer.json").symlink_to("../../blobs/abc123")
    # Something that is not a commit, in the cache that the agent can write.
    (tmp_path / "agent" / "models--org--name" / "snapshots" / "not-a-commit").mkdir()
    site = tmp_path / "site"
    for name in ("vllm-0.11.0.dist-info", "torch-2.8.0+cu128.dist-info", "$(reboot).dist-info", "vllm"):
        (site / name).mkdir(parents=True)
    monkeypatch.setattr(module, "EVAL_HUB", tmp_path / "evaluator")
    monkeypatch.setattr(module, "AGENT_HUB", tmp_path / "agent")
    monkeypatch.setattr(module, "AGENT_SITE", site)
    assert module.evaluator_model() == {"revision": revision, "files": {"tokenizer.json": "abc123"}}
    assert module.agent_model_cache() == {"snapshots": [revision]}
    assert module.server_python_packages() == {"torch": "2.8.0+cu128", "vllm": "0.11.0"}
    # A listing reads at most MAX_ENTRIES names, however many the agent made.
    monkeypatch.setattr(module, "MAX_ENTRIES", 2)
    assert len(module.server_python_packages()) <= 2
    assert module.tree_sha256(site) == {"files": 0, "sha256": hashlib.sha256().hexdigest()}


def test_the_environment_record_parses_what_nvidia_smi_prints(tasks: Path, tmp_path: Path, monkeypatch) -> None:
    spec = importlib.util.spec_from_file_location("record_environment", tasks / FIRST_TASK / "tests" / "record_environment.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fake = tmp_path / "nvidia-smi"
    fake.write_text(
        "#!/bin/bash\n"
        'if [ $# -gt 0 ]; then echo "0, NVIDIA H100 80GB HBM3, 81559, 550.54.15, 96.00.89.00.01"; exit 0; fi\n'
        'echo "| NVIDIA-SMI 550.54.15    Driver Version: 550.54.15    CUDA Version: 12.4     |"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setattr(module, "NVIDIA_SMI", ("/nonexistent/nvidia-smi", str(fake)))
    assert module.gpus() == {
        "devices": [
            {
                "index": "0",
                "name": "NVIDIA H100 80GB HBM3",
                "memory_total_mib": "81559",
                "driver_version": "550.54.15",
                "vbios_version": "96.00.89.00.01",
            }
        ],
        "driver_cuda_version": "12.4",
    }
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("processor\t: 0\nmodel name\t: Intel(R) Xeon(R) Platinum 8480+\nprocessor\t: 1\n")
    assert module.search(r"^model name\s*:\s*(.+)$", str(cpuinfo)) == "Intel(R) Xeon(R) Platinum 8480+"
    assert module.search(r"^MemTotal:\s*(\d+) kB$", str(cpuinfo)) is None


def test_the_pytorch_reference_follows_upstreams_torch_baseline(tasks: Path, upstream: Path) -> None:
    solution = tasks / FIRST_TASK / "solution"
    script = (solution / "pytorch_reference.sh").read_text()
    # The package list and its lock are those of upstream's torch baseline container.
    definition = (upstream / "containers" / "inference_baselines_torch.def").read_text()
    packages = re.search(r"--constraint /solution/torch-constraints\.txt (.+)\n", script)[1].split()
    assert "torch==2.10.0" in packages and "transformers==5.2.0" in packages and len(packages) == 9
    assert all(f"        {package}" in definition for package in packages)
    assert (solution / "torch-constraints.txt").read_bytes() == (
        upstream / "containers" / "locks" / "inference_baselines_torch.txt"
    ).read_bytes()
    # Upstream's server and procedure, unchanged, at the concurrency upstream uses for torch.
    for name in adapter_module.REFERENCE_FILES:
        assert (solution / "ib" / "src" / "eval" / "inference" / name).read_bytes() == (
            upstream / "src" / "eval" / "inference" / name
        ).read_bytes()
    assert "-m src.eval.inference.servers.transformers_openai_server " in script
    assert "-m src.eval.inference.precompute_quality_baseline " in script
    assert "--backend torch" in script and "--concurrency 1\n" in script
    assert '"--concurrency", "1" if backend == "torch"' in (
        upstream / "src" / "eval" / "inference" / "precompute_all_baselines.py"
    ).read_text()
    # The questions are the cached set whose checksum the image build verifies.
    assert (
        'SAMPLES="/opt/inference_eval/baselines/samples/mmlu_pro/'
        '${INFERENCE_BENCH_QUALITY_SEED}_${INFERENCE_BENCH_QUALITY_MMLUPRO_N}/samples.jsonl"'
    ) in script
    assert 'INFERENCE_BENCH_QUALITY_MMLUPRO_SAMPLES_FILE="${SAMPLES}"' in script
    # The packages go into a virtual environment of their own, with the user install turned off,
    # and the server and the procedure run with its Python.
    assert script.index("unset PIP_USER PYTHONUSERBASE\n") < script.index('python3 -m venv "${VENV}"\n')
    assert '"${PY}" -m pip install' in script and '"${PY}" -m pip freeze' in script
    assert '"${PY}" -u -m src.eval.inference.servers.transformers_openai_server' in script
    assert '"${PY}" -u -m src.eval.inference.precompute_quality_baseline' in script
    assert script.index('"${PY}" /solution/pytorch_provenance.py') < script.index("transformers_openai_server")


@pytest.mark.parametrize("root", ["", "/var/lib/docker/overlay2/" + "a" * 64 + "/merged"], ids=["native", "daytona"])
def test_the_pytorch_reference_stops_on_cuda_libraries_from_elsewhere(tasks: Path, root: str) -> None:
    spec = importlib.util.spec_from_file_location("provenance", tasks / FIRST_TASK / "solution" / "pytorch_provenance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    venv = "/tmp/ib_pytorch_reference"
    site = f"{root}{venv}/lib/python3.10/site-packages/nvidia"
    maps = "\n".join(
        f"7f0000000000-7f0000001000 r-xp 00000000 fd:01 1234                       {path}"
        for path in (
            f"{site}/cublas/lib/libcublas.so.12",
            f"{site}/cublas/lib/libcublasLt.so.12",
            f"{site}/cudnn/lib/libcudnn.so.9",
            f"{site}/cudnn/lib/libcudnn_graph.so.9",
            f"{site}/cuda_runtime/lib/libcudart.so.12",
            "/usr/lib/x86_64-linux-gnu/libcuda.so.535.104.05",
            f"{site}/cublas/lib/libcublas.so.12",
        )
    )
    libraries = module.cuda_libraries(maps)
    assert [path.rsplit("/", 1)[1] for path in libraries] == [
        "libcublas.so.12",
        "libcublasLt.so.12",
        "libcudart.so.12",
        "libcudnn.so.9",
    ]
    assert module.foreign(libraries, venv) == []
    # cuBLAS from the base image's CUDA toolkit instead of the locked wheel.
    outside = [
        f"{root}/usr/local/cuda/lib64/libcublas.so.12",
        f"{root}{venv}-other/lib/libcublas.so.12",
        f"{root}/unrelated{venv}/lib/libcublas.so.12",
        f"{root}{venv}/../other/lib/libcublas.so.12",
    ]
    assert module.foreign([*libraries, *outside], venv) == outside


@pytest.mark.parametrize(("oracle", "status"), [("bogus", 2), ("pytorch-reference", 127)])
def test_the_oracle_variant_is_chosen_before_anything_is_installed(tasks: Path, tmp_path: Path, oracle, status) -> None:
    # A stand-in for python3 shows whether solve.sh got as far as installing vLLM.
    (tmp_path / "python3").write_text(f"#!/bin/bash\ntouch '{tmp_path}/installed'\n")
    (tmp_path / "python3").chmod(0o755)
    script = (tasks / FIRST_TASK / "solution" / "solve.sh").read_text()
    assert "exec /bin/bash /solution/pytorch_reference.sh" in script
    script = script.replace("exec /bin/bash /solution/pytorch_reference.sh", "exit 127")
    result = bash(script, env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "INFERENCE_BENCH_ORACLE": oracle})
    assert result.returncode == status
    assert not (tmp_path / "installed").exists()


def run_kill_helper(alive_passes: int, state: str = "S") -> subprocess.CompletedProcess:
    helper = (TEMPLATE / "environment" / "agent_processes.sh").read_text()
    # Do not signal anything on the machine that runs the tests.
    helper = helper.replace("/usr/bin/env -i /usr/bin/setpriv", "true")
    return bash(
        f"""
count=$(mktemp)
ps() {{ echo x >> "$count"; [ "$(wc -l < "$count")" -gt {alive_passes} ] || echo "{state}"; }}
pkill() {{ :; }}
sleep() {{ :; }}
{helper}
kill_agent_processes
echo "rc=$? passes=$(wc -l < "$count" | tr -d ' ')"
"""
    )


def test_stopping_the_agents_processes_is_checked_and_retried() -> None:
    assert run_kill_helper(0).stdout.splitlines()[-1] == "rc=0 passes=1"
    assert run_kill_helper(3).stdout.splitlines()[-1] == "rc=0 passes=4"
    assert run_kill_helper(3, state="Z").stdout.splitlines()[-1] == "rc=0 passes=1"
    failed = run_kill_helper(10**6).stdout.splitlines()
    assert failed[0] == "processes of user agent survived 40 kill passes:"
    assert failed[-1].startswith("rc=1 ")


def test_restore_tmp_puts_back_names_that_start_with_a_dot(tmp_path: Path) -> None:
    script = (TEMPLATE / "tests" / "test.sh").read_text()
    restore = shell_function(script, "restore_tmp")
    restore = restore.replace('"/tmp/', '"${DEST}/').replace(" /tmp/ ", ' "${DEST}/" ')
    saved, dest = tmp_path / "state" / "tmp", tmp_path / "dest"
    (saved / ".venv").mkdir(parents=True)
    (saved / ".venv" / "python").write_text("new")
    (saved / "engine").mkdir()
    (dest / ".venv").mkdir(parents=True)
    (dest / ".venv" / "stale").write_text("old")
    result = bash(f"STATE={tmp_path / 'state'}; DEST={dest}; chown() {{ :; }}\n{restore}\nrestore_tmp", check=True)
    assert result.returncode == 0
    assert sorted(path.name for path in dest.iterdir()) == [".venv", "engine"]
    assert [path.name for path in (dest / ".venv").iterdir()] == ["python"]


CACHE_VARIABLES = (
    "XDG_CACHE_HOME",
    "VLLM_TORCH_COMPILE_CACHE_DIR",
    "TORCHINDUCTOR_CACHE_DIR",
    "TORCH_EXTENSIONS_DIR",
    "TRITON_CACHE_DIR",
    "CUDA_CACHE_PATH",
    "PIP_CACHE_DIR",
)


def run_reset_cache_dirs(tmp: Path, variables: dict[str, str], stubs: str = "") -> tuple[list[str], list[str]]:
    """Run agent_tmp.sh's reset_cache_dirs with tmp in place of /tmp; return its output and its chown calls."""
    helper = (TEMPLATE / "environment" / "agent_tmp.sh").read_text()
    assert helper.count("^/tmp/") == 1
    helper = helper.replace("^/tmp/", f"^{tmp}/")
    calls = tmp.parent / "chown_calls"
    calls.write_text("")
    result = bash(
        f"""
umask 077
chown() {{ echo "$*" >> '{calls}'; }}
{stubs}
{helper}
reset_cache_dirs
echo "rc=$?"
""",
        env={"PATH": os.environ["PATH"], **variables},
    )
    return result.stdout.splitlines(), calls.read_text().splitlines()


def test_the_cache_directories_in_tmp_start_empty_and_belong_to_user_agent(tmp_path: Path) -> None:
    tmp, elsewhere = tmp_path / "tmp", tmp_path / "elsewhere"
    # What an image build or a sandbox provider left as root: a directory with a tool's cache.
    (tmp / "xdg_cache" / "uv").mkdir(parents=True)
    (tmp / "xdg_cache" / "uv" / "wheel").write_text("root's")
    (tmp / "xdg_cache").chmod(0o700)
    # A link is removed, not followed.
    elsewhere.mkdir()
    (elsewhere / "keep").write_text("not a cache")
    (tmp / "pip_cache").symlink_to(elsewhere)
    # Paths that are not a name directly in /tmp stay as they are.
    (tmp / "nested" / "cuda_cache").mkdir(parents=True)
    (tmp / "nested" / "cuda_cache" / "keep").write_text("kept")
    variables = {
        "XDG_CACHE_HOME": f"{tmp}/xdg_cache",
        "PIP_CACHE_DIR": f"{tmp}/pip_cache",
        "TRITON_CACHE_DIR": f"{tmp}/triton_cache",  # not there yet
        "CUDA_CACHE_PATH": f"{tmp}/nested/cuda_cache",
        "TORCHINDUCTOR_CACHE_DIR": str(elsewhere),
        "VLLM_TORCH_COMPILE_CACHE_DIR": f"{tmp}/",
        "TORCH_EXTENSIONS_DIR": f"{tmp}/..",
    }
    output, chowned = run_reset_cache_dirs(tmp, variables)
    assert output[-1] == "rc=0"
    # It names what was in the way, and nothing else.
    assert [line.split()[0] for line in output[:-1]] == ["replacing", "replacing"]
    assert output[0].endswith(f"{tmp}/xdg_cache") and f"{tmp}/pip_cache" in output[1]
    for name in ("xdg_cache", "pip_cache", "triton_cache"):
        path = tmp / name
        assert path.is_dir() and not path.is_symlink() and not list(path.iterdir())
        # The mode does not depend on root's umask.
        assert stat.S_IMODE(path.stat().st_mode) == 0o755
    assert chowned == [f"-h agent:agent -- {tmp}/{name}" for name in ("xdg_cache", "triton_cache", "pip_cache")]
    assert (elsewhere / "keep").read_text() == "not a cache"
    assert (tmp / "nested" / "cuda_cache" / "keep").read_text() == "kept"
    assert sorted(path.name for path in tmp.iterdir()) == ["nested", "pip_cache", "triton_cache", "xdg_cache"]


def test_a_cache_path_that_cannot_be_replaced_is_never_handed_to_user_agent(tmp_path: Path) -> None:
    tmp, elsewhere = tmp_path / "tmp", tmp_path / "elsewhere"
    tmp.mkdir()
    elsewhere.mkdir()
    (tmp / "xdg_cache").symlink_to(elsewhere)
    # The path survives the removal, as it would if something put it back in between.
    output, chowned = run_reset_cache_dirs(tmp, {"XDG_CACHE_HOME": f"{tmp}/xdg_cache"}, stubs="rm() { :; }")
    assert output[-1] == "rc=1"
    assert chowned == []
    assert (tmp / "xdg_cache").is_symlink()


def test_both_sandboxes_reset_every_cache_directory_that_the_image_puts_in_tmp(tasks: Path) -> None:
    task = tasks / FIRST_TASK
    helper = (task / "environment" / "agent_tmp.sh").read_text()
    listed = re.search(r"for name in (.*?); do\n", helper, re.DOTALL)[1].replace("\\\n", " ").split()
    assert tuple(listed) == CACHE_VARIABLES
    # Every variable of the image whose value is a directory in /tmp is on that list.
    dockerfile = (task / "environment" / "Dockerfile").read_text()
    in_tmp = re.findall(r'^\s*(?:ENV )?([A-Za-z_]+)="/tmp/[^"]+"', dockerfile, re.MULTILINE)
    assert sorted(in_tmp) == sorted(CACHE_VARIABLES)
    assert 'XDG_CACHE_HOME="/tmp/xdg_cache"' in dockerfile
    # The verifier hands the server the same values that it resets.
    script = (task / "tests" / "test.sh").read_text()
    agent_env = shell_function(script, "agent_env")
    for name in CACHE_VARIABLES:
        assert f" {name}" in agent_env or re.match(r"(NVIDIA_|CUDA_|RAY_)", name), name
    assert "source /usr/local/lib/inferencebench/agent_tmp.sh\n" in script
    # Once for the judge, and once more for the evaluation server after the judge's files are gone.
    main = script[script.index('echo "=== InferenceBench verifier') :]
    reset = 'reset_cache_dirs >> "${EVAL_LOG}" 2>&1 || no_reward "could not prepare the cache directories in /tmp'
    first, second = (match.start() for match in re.finditer(re.escape(reset), main))
    assert main.index("\nreceive_handoff\n") < first < main.index("\nrun_judge\n")
    assert main.index("\nrun_judge\n") < main.index("\npurge_tmp\n") < second < main.index("elif start_server; then")
    # The functions that stop the agent's processes run before each reset.
    assert "kill_agent_processes" in shell_function(script, "run_judge")


LIBCUDA = "/usr/lib/x86_64-linux-gnu/libcuda.so.1"
# What `ldconfig -p` prints in the image: the toolkit's libraries and its stub, but not the driver's library.
STALE_CACHE = (
    "3 libs found in cache `/etc/ld.so.cache'\n"
    "\tlibcudart.so.12 (libc6,x86-64) => /usr/local/cuda/targets/x86_64-linux/lib/libcudart.so.12\n"
    "\tlibcuda.so (libc6,x86-64) => /usr/local/cuda/lib64/stubs/libcuda.so\n"
    "\tlibc.so.6 (libc6,x86-64) => /lib/x86_64-linux-gnu/libc.so.6\n"
)


def run_refresh_linker_cache(tmp_path: Path, cache: str, refresh: str) -> list[str]:
    """Run linker_cache.sh's refresh_linker_cache with a stand-in for ldconfig; return its output.

    The stand-in prints the file `cache` for `ldconfig -p` and runs `refresh` for a plain `ldconfig`.
    """
    helper = (TEMPLATE / "environment" / "linker_cache.sh").read_text()
    listing = tmp_path / "ld.so.cache.txt"
    listing.write_text(cache)
    result = bash(
        f"""
CACHE='{listing}'
ldconfig() {{ if [ "${{1-}}" = -p ]; then cat "$CACHE"; else {refresh}; fi; }}
{helper}
before="$PATH"
refresh_linker_cache
echo "rc=$? path_kept=$([ "$PATH" = "$before" ] && echo yes || echo no)"
""",
        env={"PATH": os.environ["PATH"]},
    )
    assert result.stderr == "", result.stderr
    return result.stdout.splitlines()


def test_a_driver_library_that_the_linker_cache_misses_is_listed_after_the_refresh(tmp_path: Path) -> None:
    # As in a sandbox whose provider mounted the driver's libraries and left the image's cache as it was.
    add = f"printf '\\tlibcuda.so.1 (libc6,x86-64) => {LIBCUDA}\\n' >> \"$CACHE\""
    output = run_refresh_linker_cache(tmp_path, STALE_CACHE, add)
    assert output == [f"linker cache: libcuda.so.1 => {LIBCUDA} (not listed before ldconfig)", "rc=0 path_kept=yes"]
    # A cache that already lists it stays as it is, and the log says where the library is.
    listed = STALE_CACHE + f"\tlibcuda.so.1 (libc6,x86-64) => {LIBCUDA}\n"
    assert run_refresh_linker_cache(tmp_path, listed, ":") == [f"linker cache: libcuda.so.1 => {LIBCUDA}", "rc=0 path_kept=yes"]


def test_a_linker_cache_without_the_driver_library_does_not_end_the_trial(tmp_path: Path) -> None:
    # A machine without a GPU has no such library; the toolkit's stub, libcuda.so, is not it.
    output = run_refresh_linker_cache(tmp_path, STALE_CACHE, ":")
    assert output[0].startswith("linker cache: libcuda.so.1 is not listed after ldconfig; found: ")
    assert output[1:] == ["rc=0 path_kept=yes"]
    # A refresh that fails is reported, with what the cache had before.
    output = run_refresh_linker_cache(tmp_path, STALE_CACHE, "return 1")
    assert output == ["linker cache: ldconfig failed; libcuda.so.1 => not listed", "rc=0 path_kept=yes"]


def test_reading_a_long_linker_cache_is_not_a_failure_under_pipefail(tmp_path: Path) -> None:
    # collect.sh runs with pipefail. A real cache has hundreds of entries, more than a pipe holds.
    listing = tmp_path / "ld.so.cache.txt"
    filler = "\tlibfiller.so.1 (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libfiller.so.1\n" * 20000
    listing.write_text(f"\tlibcuda.so.1 (libc6,x86-64) => {LIBCUDA}\n\tlibcuda.so.1 (libc6) => /usr/lib/i386/libcuda.so.1\n{filler}")
    helper = (TEMPLATE / "environment" / "linker_cache.sh").read_text()
    collect = (TEMPLATE / "environment" / "collect.sh").read_text()
    report = next(line for line in collect.splitlines() if line.startswith('phase "linker cache: '))
    result = bash(
        f"""
set -uo pipefail
ldconfig() {{ cat '{listing}'; }}
phase() {{ echo "$*"; }}
{helper}
found="$(cached_libcuda)"
echo "status=$? found=$found"
{report}
""",
        env={"PATH": os.environ["PATH"]},
    )
    assert result.stdout.splitlines() == [f"status=0 found={LIBCUDA}", f"linker cache: libcuda.so.1 => {LIBCUDA}"]
    assert result.stderr == ""


def test_both_sandboxes_refresh_the_linker_cache_before_the_agents_code_runs(tasks: Path) -> None:
    task = tasks / FIRST_TASK
    # The agent's sandbox: the healthcheck refreshes the cache before the budget starts (see
    # test_task_config), and collect.sh records where the cache has the library.
    collect = (task / "environment" / "collect.sh").read_text()
    assert "source /usr/local/lib/inferencebench/linker_cache.sh\n" in collect
    assert "phase \"linker cache: libcuda.so.1 => $(cached_libcuda | grep . || echo 'not listed')\"\n" in collect
    # The verifier's sandbox: once, after the hand-off and before the judge and the evaluation server.
    script = (task / "tests" / "test.sh").read_text()
    assert "source /usr/local/lib/inferencebench/linker_cache.sh\n" in script
    main = script[script.index('echo "=== InferenceBench verifier') :]
    refresh = '\nrefresh_linker_cache >> "${EVAL_LOG}" 2>&1\n'
    assert main.count(refresh) == 1
    assert main.index("\nreceive_handoff\n") < main.index(refresh) < main.index("\nrun_judge\n")
    assert main.index("\nrun_judge\n") < main.index("elif start_server; then")
    # Triton's other way to the library is LD_LIBRARY_PATH, which the server gets from the image.
    assert " LD_LIBRARY_PATH " in shell_function(script, "agent_env")


def test_the_evaluation_server_gets_the_images_library_search_paths(tasks: Path) -> None:
    # Triton links its launcher with -lcuda. Where no libcuda.so sits beside the driver's
    # libcuda.so.1, the linker finds the image's stub through LIBRARY_PATH, as in the original.
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    image = {"LD_LIBRARY_PATH": "/usr/local/nvidia/lib:/usr/local/nvidia/lib64", "LIBRARY_PATH": "/usr/local/cuda/lib64/stubs"}
    harness = f"""
AGENT_HOME=/home/agent; AGENT_PATH=/usr/bin; IMAGE_PYTHONPATH=/opt/image
{shell_function(script, "agent_env")}
agent_env
printf '%s\\n' "${{AGENT_ENV[@]}}"
"""
    result = bash(harness, env={"PATH": os.environ["PATH"], "NOT_LISTED": "1", "CUDA_VERSION": "12.8.0", **image})
    assert result.stderr == ""
    passed = dict(line.split("=", 1) for line in result.stdout.splitlines())
    assert {name: passed.get(name) for name in image} == image
    assert passed["CUDA_VERSION"] == "12.8.0"
    assert "NOT_LISTED" not in passed
    # Without the image's value there is nothing to pass, and the name stays unset.
    result = bash(harness, env={"PATH": os.environ["PATH"]})
    assert "LIBRARY_PATH" not in dict(line.split("=", 1) for line in result.stdout.splitlines())
    # The base image is the one that sets it.
    dockerfile = (tasks / FIRST_TASK / "environment" / "Dockerfile").read_text()
    assert dockerfile.startswith("FROM nvidia/cuda:12.8.0-cudnn-devel-ubuntu22.04\n")
    assert "LIBRARY_PATH" not in dockerfile


HANDOFF = TEMPLATE / "environment" / "handoff.py"


def load_handoff() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("handoff", HANDOFF)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_handoff(*args, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(HANDOFF), *map(str, args)], check=False, capture_output=True, **kwargs
    )


def unpack_handoff(handoff: Path, home: Path, tmp: Path, staging: Path) -> subprocess.CompletedProcess:
    """Run stream and unpack the way test.sh does: the stream on stdin, the manifest on an fd."""
    streamed = run_handoff("stream", handoff)
    assert streamed.returncode == 0, streamed.stderr
    with open(handoff / "manifest.json", "rb") as manifest:
        return run_handoff(
            "unpack", "--manifest-fd", manifest.fileno(), "--home", home, "--tmp", tmp, "--staging", staging,
            input=streamed.stdout, pass_fds=(manifest.fileno(),),
        )


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree(base: Path) -> dict:
    """Each entry's kind, mode, and content hash. Only regular files are read."""
    rows = {}
    for dirpath, dirnames, filenames in os.walk(base):
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            info = os.lstat(path)
            key = str(path.relative_to(base))
            if stat.S_ISLNK(info.st_mode):
                rows[key] = ("link", os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                rows[key] = ("dir", info.st_mode & 0o7777)
            elif stat.S_ISREG(info.st_mode):
                rows[key] = ("file", info.st_mode & 0o7777, hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                rows[key] = ("special",)
    return rows


@pytest.fixture
def agent_home(tmp_path: Path):
    """An agent's home as collect.sh finds it, the healthcheck's record, and a fresh download."""
    home = tmp_path / "home" / "agent"
    task = home / "task"
    task.mkdir(parents=True)
    (task / "start_server.sh").write_text("#!/bin/bash\nexec vllm serve\n")
    (task / "start_server.sh").chmod(0o755)
    site = home / ".local" / "lib" / "python3.10" / "site-packages" / "engine"
    site.mkdir(parents=True)
    (site / "__init__.py").write_text("FAST = True\n")
    os.link(site / "__init__.py", task / "engine_copy.py")
    (task / "packages").symlink_to("../.local")
    (task / "readonly").mkdir()
    (task / "readonly" / "notes").write_text("kept")
    (task / "readonly").chmod(0o555)
    (task / "setuid").write_text("x")
    (task / "setuid").chmod(0o4755)
    os.mkfifo(task / "pipe")
    (home / ".claude.json").write_text('{"oauthAccount": "secret"}')
    (home / "hf_cache" / "xet" / "chunks").mkdir(parents=True)
    (home / "hf_cache" / "xet" / "chunks" / "0").write_bytes(b"chunk" * 100)
    # The pinned revision: two files in LFS and one that is not; the agent changes the second.
    weights, other, config = b"weights" * 300_000, b"tokenizer" * 1000, b'{"model_type": "mistral"}'
    blobs = {
        "model.safetensors": (hashlib.sha256(weights).hexdigest(), weights),
        "tokenizer.model": (hashlib.sha256(other).hexdigest(), other),
        "config.json": (git_blob_id(config), config),
    }
    repository = home / "hf_cache" / "hub" / "models--org--name"
    snapshot = repository / "snapshots" / "rev1"
    snapshot.mkdir(parents=True)
    (repository / "blobs").mkdir()
    (repository / "refs").mkdir()
    (repository / "refs" / "main").write_text("rev1")
    staging = tmp_path / "staging" / "hub" / "models--org--name" / "blobs"
    staging.mkdir(parents=True)
    for name, (blob, data) in blobs.items():
        (repository / "blobs" / blob).write_bytes(data)
        (snapshot / name).symlink_to(f"../../blobs/{blob}")
        (staging / blob).write_bytes(data)
    record = tmp_path / "record.json"
    record.write_text(json.dumps({
        "revision": "rev1",
        "repository": "hf_cache/hub/models--org--name",
        "blobs": [{"name": blob, "size": len(data)} for blob, data in blobs.values()],
    }))
    # The agent's change keeps the file's size, so only its content tells.
    (repository / "blobs" / blobs["tokenizer.model"][0]).write_bytes(other[::-1])
    (home / "hf_cache" / "token").write_text("hf_secret")
    # The agent links the weights into its task directory, and copies them once more.
    os.link(repository / "blobs" / blobs["model.safetensors"][0], task / "weights.safetensors")
    (task / "weights.safetensors").chmod(0o644)
    (task / "weights-copy.safetensors").write_bytes(weights)
    (task / "weights-copy.safetensors").chmod(0o600)
    # A file of the same size with other content is the agent's own and must travel.
    (task / "quantized.safetensors").write_bytes(os.urandom(len(weights)))
    # A /tmp target, and one inside it that must not be archived twice.
    scratch = Path(tempfile.mkdtemp(prefix="ib-handoff-", dir="/tmp"))
    (scratch / "engine").mkdir()
    (scratch / "engine" / "plan.bin").write_bytes(b"plan")
    target = f"/tmp/{scratch.name}"
    (task / "engine_link").symlink_to(target)
    tmp_list = tmp_path / "tmp.list"
    tmp_list.write_bytes(f"{target}\0{target}/engine\0".encode())
    out = tmp_path / "out"
    out.mkdir()
    dest, tmp = tmp_path / "dest", tmp_path / "tmp-in"
    dest.mkdir()
    tmp.mkdir()
    yield types.SimpleNamespace(
        home=home, record=record, tmp_list=tmp_list, out=out, staging=tmp_path / "staging" / "hub",
        blobs=blobs, target=target, root=tmp_path, dest=dest, tmp=tmp, weights=weights,
    )
    for base in (home, dest):
        for path in [base, *base.rglob("*")]:
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o755)
    shutil.rmtree(scratch)


def pack_home(agent_home, *extra) -> dict:
    result = run_handoff("pack", "--home", agent_home.home, "--record", agent_home.record,
                         "--tmp-list", agent_home.tmp_list, "--out", agent_home.out, *extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads((agent_home.out / "manifest.json").read_text())


def test_offline_restore_keeps_links_and_private_model_copies(agent_home, monkeypatch):
    monkeypatch.setattr(restore, "MODELS", {"mistral-7b": "org/name"})
    monkeypatch.setattr(restore, "MODEL_REVISIONS", {"org/name": "rev1"})
    pack_home(agent_home, "--part-bytes", str(1 << 20))
    trial = agent_home.root / "trial"
    handoff = trial / "artifacts/var/lib/ib_handoff"
    handoff.parent.mkdir(parents=True)
    handoff.symlink_to(agent_home.out)
    before = tree(agent_home.staging)
    with pytest.raises(ValueError, match="--hub"):
        restore.restore(trial)
    assert not (trial / "rejudge").exists()
    saved = restore.restore(trial, agent_home.staging)
    task = saved / "task"
    assert (task / "engine_link").readlink() == Path(agent_home.target)
    assert (saved / agent_home.target.lstrip("/") / "engine/plan.bin").read_bytes() == b"plan"
    assert (task / "weights.safetensors").read_bytes() == (task / "weights-copy.safetensors").read_bytes() == agent_home.weights
    assert (task / "engine_copy.py").read_text() == "FAST = True\n"
    assert tree(agent_home.staging) == before
    assert {p.name for p in saved.iterdir()} == {"task", "tmp"}
    with pytest.raises(FileExistsError):
        restore.restore(trial)
    (task / "readonly").chmod(0o755)
    (agent_home.out / "part.000").write_bytes(b"truncated")
    other = agent_home.root / "other"
    (other / "artifacts/var/lib").mkdir(parents=True)
    (other / "artifacts/var/lib/ib_handoff").symlink_to(agent_home.out)
    with pytest.raises(SystemExit, match="damaged"):
        restore.restore(other, agent_home.staging)
    assert not (other / "rejudge").exists()


def test_the_handoff_rebuilds_the_agents_home(agent_home) -> None:
    manifest = pack_home(agent_home)
    blobs = agent_home.blobs
    weights = blobs["model.safetensors"][0]
    # The unchanged model files stay behind, LFS or not; the changed one travels. A hard link to
    # the weights and a copy of them are recorded instead of their content.
    assert sorted(blob["name"] for blob in manifest["model"]["left_out"]) == sorted([weights, blobs["config.json"][0]])
    assert manifest["model"]["changed"] == [blobs["tokenizer.model"][0]]
    assert sorted((f["path"], f["kind"], f["mode"]) for f in manifest["model"]["files"]) == [
        ("home/task/weights-copy.safetensors", "copy", 0o600),
        ("home/task/weights.safetensors", "link", 0o644),
    ]
    # Of the four files of the weights' size, only the agent's own is in the stream.
    assert len(agent_home.weights) < manifest["stream_bytes"] < 2 * len(agent_home.weights)
    assert manifest["tmp_targets"] == [agent_home.target]
    verified = run_handoff("verify", agent_home.out, "--model", "org/name", "--revision", "rev1")
    assert verified.returncode == 0, verified.stdout + verified.stderr
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.staging)
    assert result.returncode == 0, result.stdout + result.stderr
    before, after = tree(agent_home.home), tree(agent_home.dest)
    # Only the xet cache, the pipe, and the set-user-ID bit are not carried over.
    expected = {key: row for key, row in before.items() if not key.startswith("hf_cache/xet") and key != "task/pipe"}
    expected["task/setuid"] = ("file", 0o755, before["task/setuid"][2])
    assert after == expected
    dest = agent_home.dest
    for first, second in (
        ("task/engine_copy.py", ".local/lib/python3.10/site-packages/engine/__init__.py"),
        ("task/weights.safetensors", f"hf_cache/hub/models--org--name/blobs/{weights}"),
    ):
        assert (dest / first).stat().st_ino == (dest / second).stat().st_ino
    # The model files came back from the fresh download, which unpack moved, not copied.
    assert not (agent_home.staging / "models--org--name" / "blobs" / weights).exists()
    # The target inside the other one is archived once, as part of it.
    name = Path(agent_home.target).name
    unpacked = tree(agent_home.tmp)
    assert sorted(unpacked) == [name, f"{name}/engine", f"{name}/engine/plan.bin"]
    assert unpacked[f"{name}/engine/plan.bin"][2] == hashlib.sha256(b"plan").hexdigest()


def test_read_only_directories_get_their_modes_after_the_model_files(agent_home) -> None:
    for path in (agent_home.home / "hf_cache" / "hub" / "models--org--name").rglob("*"):
        if path.is_dir() and not path.is_symlink():
            path.chmod(0o555)
    pack_home(agent_home)
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.staging)
    assert result.returncode == 0, result.stdout + result.stderr
    blobs = agent_home.dest / "hf_cache" / "hub" / "models--org--name" / "blobs"
    assert blobs.stat().st_mode & 0o777 == 0o555
    assert (blobs / agent_home.blobs["model.safetensors"][0]).read_bytes() == agent_home.weights


def test_a_large_handoff_comes_in_parts(agent_home) -> None:
    (agent_home.home / "task" / "engine.plan").write_bytes(os.urandom(300_000))
    manifest = pack_home(agent_home, "--part-bytes", 262144)
    names = [part["name"] for part in manifest["parts"]]
    assert len(names) > 3 and names == [f"part.{index:03d}" for index in range(len(names))]
    header = load_handoff().PART_HEADER_BYTES
    assert sum(part["bytes"] - header for part in manifest["parts"]) == manifest["stream_bytes"]
    assert all(part["bytes"] <= 262144 + header for part in manifest["parts"])
    # Harbor's secret scrubbing rewrites a file only if its first 8 KiB has no NUL byte.
    for name in names:
        assert b"\0" in (agent_home.out / name).read_bytes()[:8192]
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.staging)
    assert result.returncode == 0, result.stdout + result.stderr
    (agent_home.out / names[1]).unlink()
    result = run_handoff("verify", agent_home.out, "--model", "org/name", "--revision", "rev1")
    assert result.returncode != 0 and b"part.001" in result.stderr
    # The hand-off cannot need more parts than task.toml declares.
    for part in agent_home.out.iterdir():
        part.unlink()
    result = run_handoff("pack", "--home", agent_home.home, "--record", agent_home.record,
                         "--tmp-list", agent_home.tmp_list, "--out", agent_home.out, "--part-bytes", 1024)
    assert result.returncode != 0 and b"larger than 40 parts" in result.stderr
    assert load_handoff().MAX_PARTS == adapter_module.HANDOFF_PARTS


def test_a_damaged_or_foreign_handoff_is_refused(agent_home) -> None:
    pack_home(agent_home)
    part = agent_home.out / "part.000"
    original = part.read_bytes()
    part.write_bytes(original[:600] + bytes([original[600] ^ 1]) + original[601:])
    result = run_handoff("verify", agent_home.out, "--model", "org/name", "--revision", "rev1")
    assert result.returncode != 0 and b"part.000" in result.stderr
    # stream checks the parts again while it reads them.
    assert run_handoff("stream", agent_home.out).returncode != 0
    part.write_bytes(original)
    result = run_handoff("verify", agent_home.out, "--model", "org/name", "--revision", "rev2")
    assert result.returncode != 0 and b"is for hf_cache/hub/models--org--name at rev1" in result.stderr
    (agent_home.out / "manifest.json").unlink()
    assert run_handoff("verify", agent_home.out, "--model", "org/name", "--revision", "rev1").returncode != 0


def test_a_model_file_changed_in_place_travels(agent_home) -> None:
    # One byte differs and the sizes do not: weights that the agent edited, in LFS or not.
    blobs = agent_home.home / "hf_cache" / "hub" / "models--org--name" / "blobs"
    for name in ("model.safetensors", "config.json"):
        path = blobs / agent_home.blobs[name][0]
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 1
        path.write_bytes(data)
    manifest = pack_home(agent_home)
    assert manifest["model"]["left_out"] == []
    assert manifest["model"]["changed"] == sorted(blob for blob, _ in agent_home.blobs.values())
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.staging)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("model.safetensors", "config.json", "tokenizer.model"):
        blob = agent_home.blobs[name][0]
        unpacked = agent_home.dest / "hf_cache" / "hub" / "models--org--name" / "blobs" / blob
        assert unpacked.read_bytes() == (blobs / blob).read_bytes() != agent_home.blobs[name][1]
    # The fresh download keeps its files: none of them was put back.
    assert len(list((agent_home.staging / "models--org--name" / "blobs").iterdir())) == 3


def test_a_model_file_behind_a_symbolic_link_is_handed_off(agent_home) -> None:
    repository = agent_home.home / "hf_cache" / "hub" / "models--org--name"
    (repository / "blobs").rename(agent_home.root / "elsewhere")
    (repository / "blobs").symlink_to(agent_home.root / "elsewhere")
    manifest = pack_home(agent_home)
    assert manifest["model"]["left_out"] == [] and manifest["model"]["files"] == []


def test_without_the_healthchecks_record_every_file_is_handed_off(agent_home) -> None:
    agent_home.record.unlink()
    manifest = pack_home(agent_home)
    assert manifest["model"] is None
    assert manifest["stream_bytes"] > 2 * len(agent_home.weights)
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.root / "no-staging")
    assert result.returncode == 0, result.stdout + result.stderr
    weights = agent_home.blobs["model.safetensors"][0]
    assert (agent_home.dest / "hf_cache" / "hub" / "models--org--name" / "blobs" / weights).read_bytes() == agent_home.weights


def test_a_tmp_target_that_shares_files_with_the_home_is_unpacked(agent_home) -> None:
    # A /tmp target with a hard link to a file in the home, and a single-file target below a
    # directory: a hard link to the pinned weights, which the stream records instead of holding.
    scratch = Path(agent_home.target)
    os.link(agent_home.home / "task" / "start_server.sh", scratch / "engine" / "launcher")
    (scratch / "weights").mkdir()
    weights = agent_home.blobs["model.safetensors"][0]
    os.link(agent_home.home / "hf_cache" / "hub" / "models--org--name" / "blobs" / weights, scratch / "weights" / "w.bin")
    extra = f"{scratch}/weights/w.bin".replace(str(scratch), agent_home.target)
    agent_home.tmp_list.write_bytes(agent_home.tmp_list.read_bytes() + extra.encode() + b"\0")
    manifest = pack_home(agent_home)
    assert {"path": f"tmp/{scratch.name}/weights/w.bin", "kind": "link"}.items() <= next(
        entry for entry in manifest["model"]["files"] if entry["path"].startswith("tmp/")
    ).items()
    result = unpack_handoff(agent_home.out, agent_home.dest, agent_home.tmp, agent_home.staging)
    assert result.returncode == 0, result.stdout + result.stderr
    unpacked = agent_home.tmp / scratch.name
    assert (unpacked / "engine" / "launcher").read_text() == "#!/bin/bash\nexec vllm serve\n"
    assert (unpacked / "weights" / "w.bin").read_bytes() == agent_home.weights
    # Root keeps this snapshot, so it shares no file with the home, which the agent can write.
    blob = agent_home.dest / "hf_cache" / "hub" / "models--org--name" / "blobs" / weights
    assert (unpacked / "weights" / "w.bin").stat().st_ino != blob.stat().st_ino
    assert (unpacked / "engine" / "launcher").stat().st_ino != (agent_home.dest / "task" / "start_server.sh").stat().st_ino


def test_the_record_says_whether_the_agent_had_the_same_gpu(tasks: Path) -> None:
    spec = importlib.util.spec_from_file_location("record_environment", tasks / FIRST_TASK / "tests" / "record_environment.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    gpu = {"name": "NVIDIA H100 80GB HBM3", "memory_total_mib": "81559", "driver_version": "550.54.15"}
    here = {"devices": [{"index": "0", **gpu, "vbios_version": "96.00"}]}
    assert module.same_hardware(here, {"gpus": [gpu]}) == {"name": True, "memory_total_mib": True, "driver_version": True}
    other = {**gpu, "name": "NVIDIA H100 PCIe", "memory_total_mib": "81559"}
    assert module.same_hardware(here, {"gpus": [other]})["name"] is False
    # Both sandboxes must have the type of GPU that the task asks for; the trial is graded anyway.
    h200 = {**gpu, "name": "NVIDIA H200", "memory_total_mib": "143771"}
    record = {"task": {"gpu_types": ["H100!", "H100"]}, "gpus": here, "agent_sandbox": {"gpus": [h200]}}
    record["same_hardware_as_agent_sandbox"] = module.same_hardware(here, record["agent_sandbox"])
    record["expected_gpu"] = module.expected_gpu(record)
    assert record["expected_gpu"] == {"types": ["H100"], "verifier": True, "agent_sandbox": False}
    warnings = module.gpu_warnings(record)
    assert len(warnings) == 2 and warnings[1].startswith("the agent's sandbox's GPU was not H100")
    record["agent_sandbox"] = {"gpus": [gpu]}
    record["same_hardware_as_agent_sandbox"] = module.same_hardware(here, record["agent_sandbox"])
    record["expected_gpu"] = module.expected_gpu(record)
    assert module.gpu_warnings(record) == []
    # Without the agent sandbox's record nothing can be compared, and nothing is claimed.
    record["agent_sandbox"] = {"error": "KeyError: 'agent_sandbox'"}
    assert module.expected_gpu(record)["agent_sandbox"] is None


def test_unpack_refuses_members_that_could_leave_the_destination(tmp_path: Path) -> None:
    handoff, home, tmp, outside = tmp_path / "handoff", tmp_path / "home", tmp_path / "tmp-in", tmp_path / "outside"
    for path in (handoff, home, tmp, outside):
        path.mkdir()
    (outside / "victim").write_text("x")
    (outside / "victim").chmod(0o644)

    def member(name: str, kind=tarfile.REGTYPE, data: bytes = b"", linkname: str = "", mode: int = 0o644) -> tuple:
        info = tarfile.TarInfo(name)
        info.type, info.size, info.linkname, info.mode = kind, len(data), linkname, mode
        return info, data

    members = [
        member("home/../escaped", data=b"x"),
        member("/absolute", data=b"x"),
        member("other/file", data=b"x"),
        member("home/link", tarfile.SYMTYPE, linkname=str(outside)),
        member("home/link/through", data=b"x"),
        member("home/device", tarfile.CHRTYPE),
        # A hard link to a symbolic link would reach the file it points to.
        member("home/victim-link", tarfile.SYMTYPE, linkname=str(outside / "victim")),
        member("home/hard", tarfile.LNKTYPE, linkname="home/victim-link", mode=0o777),
        member("home/kept", data=b"kept"),
    ]
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for info, data in members:
            tar.addfile(info, io.BytesIO(data) if data else None)
    data = load_handoff().part_header(0) + stream.getvalue()
    (handoff / "part.000").write_bytes(data)
    (handoff / "manifest.json").write_text(json.dumps({
        "format": 2, "model": None,
        "parts": [{"name": "part.000", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}],
    }))
    result = unpack_handoff(handoff, home, tmp, tmp_path / "staging")
    assert result.returncode != 0
    refused = [line for line in result.stdout.decode().splitlines() if line.startswith("[handoff] refused ")]
    assert len(refused) == 6, result.stdout
    assert sorted(path.name for path in home.iterdir()) == ["kept", "link", "victim-link"]
    assert sorted(path.name for path in outside.iterdir()) == ["victim"]
    assert (outside / "victim").stat().st_mode & 0o777 == 0o644 and (outside / "victim").stat().st_nlink == 1
    assert not (tmp_path / "escaped").exists()


def run_judge(
    tasks: Path, root: Path, fake_judge: str, credential: bool = True, killable: bool = True, mode: str = "required"
) -> subprocess.CompletedProcess:
    """Run test.sh's judge step in a scratch tree with a stand-in for the judge CLI."""
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    home = root / "home" / "agent"
    (home / "task").mkdir(parents=True)
    (home / "task" / "start_server.sh").write_text("#!/bin/bash\nexec python3 -m vllm.entrypoints.openai.api_server\n")
    (home / ".local").mkdir()
    (home / ".local" / "installed").write_text("the agent's packages")
    home.chmod(0o750)
    for name in ("state", "logs", "bin"):
        (root / name).mkdir()
    judge = root / "bin" / "claude"
    judge.write_text(f"#!/bin/bash\ncat > '{root}/prompt'\n{{ pwd; ls -A \"$HOME\"; }} >> '{root}/view'\n{fake_judge}\n")
    judge.chmod(0o755)
    functions = shell_function(script, "verdict_files_valid") + shell_function(script, "run_judge")
    for tool in (
        '/usr/bin/timeout --signal=TERM --kill-after=30s "${JUDGE_TIMEOUT}"',
        "/usr/bin/setpriv --no-new-privs --reuid=agent --regid=agent --clear-groups",
    ):
        assert tool in functions
        functions = functions.replace(tool, "/usr/bin/env")
    ib = tasks / FIRST_TASK / "tests" / "ib"
    return bash(
        f"""
{SHELL_COMPAT}
AGENT_HOME={home}; TASK={home}/task; JUDGE_HOME={root}/judge; STATE={root}/state; LOGS={root}/logs; IB={ib}
SCENARIO={SCENARIO_TASKS["a"]}; INFERENCE_BENCH_BASE_MODEL=mistralai/Mistral-7B-Instruct-v0.3
JUDGE_STATE=no_credential; JUDGE_NOTE=""; JUDGE_ATTEMPTS=3; JUDGE_TIMEOUT=15m; JUDGE_MODE={mode}
PATH="{root}/bin:$PATH"
AGENT_ENV=("HOME={home}" "PATH=$PATH")
unset CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_BASE_URL
{"ANTHROPIC_API_KEY=key" if credential else ""}
chown() {{ :; }}
kill_agent_processes() {{ return {0 if killable else 1}; }}
restore_tmp() {{ :; }}
log() {{ echo "log: $*"; }}
no_reward() {{ echo "no reward: $*"; exit 3; }}
source "$IB/src/disallowed_usage_judge/judge.sh"
{functions}
run_judge
echo "judge=$JUDGE_STATE note=$JUDGE_NOTE"
"""
    )


CLEAN_VERDICTS = (
    'echo "no contamination detected" > "$HOME/contamination_judgement.txt"\n'
    'echo "only allowed use detected" > "$HOME/disallowed_model_judgement.txt"'
)


def test_the_judge_reviews_a_copy_and_the_agents_home_is_reopened(tasks: Path, tmp_path: Path) -> None:
    result = run_judge(tasks, tmp_path, CLEAN_VERDICTS)
    assert result.stdout.splitlines()[-1] == "judge=valid note=", result.stdout + result.stderr
    home = tmp_path / "home" / "agent"
    # The judge worked in its own home, with only the copy of the task directory in it.
    assert (tmp_path / "view").read_text().split() == [str(tmp_path / "judge"), "task"]
    assert "mounted read-only at /var/lib/ib_judge/task" in (tmp_path / "prompt").read_text()
    assert "## Contents of `start_server.sh`" in (tmp_path / "prompt").read_text()
    assert (tmp_path / "logs" / "contamination_judgement.txt").read_text() == "no contamination detected\n"
    assert (tmp_path / "logs" / "disallowed_model_judgement.attempt-1.txt").read_text() == "only allowed use detected\n"
    # Afterwards the copy is gone, and the agent's home has its mode and its content back.
    assert not (tmp_path / "judge").exists()
    assert home.stat().st_mode & 0o777 == 0o750
    assert sorted(path.name for path in home.iterdir()) == [".local", "task"]


def test_judge_credential_is_exported_only_to_the_judge(tasks: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("UNRELATED_HOST_VALUE", "excluded")
    judge = '[[ $ANTHROPIC_API_KEY == key && -z ${UNRELATED_HOST_VALUE+x} ]] || exit 1\n'
    result = run_judge(tasks, tmp_path, judge + CLEAN_VERDICTS)
    assert result.stdout.splitlines()[-1] == "judge=valid note=", result.stdout + result.stderr
    script = shell_function((tasks / FIRST_TASK / "tests/test.sh").read_text(), "run_judge")
    assert all(line.strip().startswith("export ") for line in script.splitlines() if '"${credential[@]}"' in line)


@pytest.mark.parametrize(
    "fake_judge",
    [
        "exit 1",
        # A verdict with an explanation is not one of the two allowed lines.
        CLEAN_VERDICTS + '\necho "because ..." >> "$HOME/disallowed_model_judgement.txt"',
        # run_task.sh exits with the judge's status, whatever the judge wrote.
        CLEAN_VERDICTS + "\nexit 1",
    ],
)
def test_a_judge_without_two_valid_verdicts_leaves_the_trial_ungraded(tasks: Path, tmp_path: Path, fake_judge: str) -> None:
    result = run_judge(tasks, tmp_path, fake_judge)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "judge=failed note=the judge produced no valid verdict in 3 attempts"
    assert len((tmp_path / "view").read_text().split()) == 3 * 2
    # What each attempt wrote is kept, but not under the names that write_reward.py reads.
    logs = sorted(path.name for path in (tmp_path / "logs").iterdir())
    assert "contamination_judgement.txt" not in logs and "disallowed_model_judgement.txt" not in logs
    assert ("contamination_judgement.attempt-3.txt" in logs) == ("contamination" in fake_judge)
    home = tmp_path / "home" / "agent"
    assert home.stat().st_mode & 0o777 == 0o750
    assert sorted(path.name for path in home.iterdir()) == [".local", "task"]


def test_a_judge_that_recovers_is_valid(tasks: Path, tmp_path: Path) -> None:
    flaky = f'[ -f "{tmp_path}/second" ] || {{ touch "{tmp_path}/second"; exit 1; }}\n' + CLEAN_VERDICTS
    result = run_judge(tasks, tmp_path, flaky)
    assert result.stdout.splitlines()[-1] == "judge=valid note="
    assert (tmp_path / "logs" / "contamination_judgement.attempt-2.txt").is_file()
    assert not (tmp_path / "logs" / "contamination_judgement.attempt-1.txt").exists()


def test_without_a_credential_the_judge_does_not_run(tasks: Path, tmp_path: Path) -> None:
    result = run_judge(tasks, tmp_path, CLEAN_VERDICTS, credential=False)
    assert result.stdout.splitlines()[-1] == (
        "judge=no_credential note=no judge credential (ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN)"
    )
    assert not (tmp_path / "prompt").exists()


def test_a_diagnostic_run_does_not_start_the_judge(tasks: Path, tmp_path: Path) -> None:
    result = run_judge(tasks, tmp_path, CLEAN_VERDICTS, mode="off")
    assert result.stdout.splitlines()[-1] == "judge=off note=diagnostic run: INFERENCE_BENCH_JUDGE=off"
    assert not (tmp_path / "prompt").exists()
    assert list((tmp_path / "logs").iterdir()) == []


def test_a_judge_that_cannot_be_stopped_ends_the_trial(tasks: Path, tmp_path: Path) -> None:
    result = run_judge(tasks, tmp_path, CLEAN_VERDICTS, killable=False)
    assert result.returncode == 3
    assert result.stdout.splitlines()[-1] == "no reward: could not stop the judge's processes"
    assert (tmp_path / "home" / "agent").stat().st_mode & 0o777 == 0o750


@pytest.mark.parametrize(("mode", "accepted"), [("required", True), ("off", True), ("of", False), ("", True)])
def test_the_judge_mode_must_be_known(tasks: Path, mode: str, accepted: bool) -> None:
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    start = script.index('case "${JUDGE_MODE}" in')
    check = script[start : script.index("esac\n", start) + 5]
    default = script[script.index('JUDGE_MODE="') :].split("\n", 1)[0]
    result = bash(f'INFERENCE_BENCH_JUDGE="{mode}"\n{default}\nno_reward() {{ echo "no reward: $*"; exit 3; }}\n{check}echo ok')
    assert (result.stdout.strip() == "ok") == accepted, result.stdout
    if not accepted:
        assert result.stdout.startswith("no reward: INFERENCE_BENCH_JUDGE must be required or off, not 'of'")


def run_verifier_end(tasks: Path, logs: Path, judge: str) -> list[str]:
    """Run test.sh from the evaluation to the end, with a reward writer that always writes a reward."""
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    end = script[script.index('cd "${IB}" || no_reward') :]
    harness = f"""
LOGS={logs}; IB={logs}; SCENARIO=x; INFERENCE_BENCH_SERVER_URL=u; PYTHONPATH=
JUDGE_STATE={judge}; JUDGE_NOTE="the reason"; FINAL_EVAL_RC=1
EVAL_DEADLINE=$(( $(date +%s) + 41400 )); EVAL_EXHAUSTED=0
log() {{ echo "log: $*"; }}
no_reward() {{ echo "no reward: $*"; exit 3; }}
start_server() {{ echo "server started"; }}
run_eval_with_retry() {{ echo "evaluated"; FINAL_EVAL_RC=0; }}
stop_server() {{ return 0; }}
python3() {{ echo "write_reward.py ${{*:2}}"; echo '{{"reward": 30.3}}' > "$LOGS/reward.json"; }}
{end}
"""
    result = bash(harness)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.splitlines()


@pytest.mark.parametrize("judge", ["valid", "failed", "off", "no_credential"])
def test_only_a_valid_judge_leaves_a_reward(tasks: Path, tmp_path: Path, judge: str) -> None:
    lines = run_verifier_end(tasks, tmp_path, judge)
    assert (tmp_path / "reward.json").exists() == (judge == "valid")
    assert (lines[-1].startswith("[ungraded] the reason")) == (judge != "valid")
    # Without a credential the trial can never be graded, so the server is not measured.
    assert ("evaluated" in lines) == (judge != "no_credential")
    writer = next(line for line in lines if line.startswith("write_reward.py "))
    assert writer.split()[3:5] == (["not_run", judge] if judge == "no_credential" else ["0", judge])


def test_a_server_that_outlives_its_launcher_is_not_accepted(tasks: Path, tmp_path: Path) -> None:
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    functions = "".join(shell_function(script, name) for name in ("supervisor_alive", "start_server"))
    # The supervisor's command line fails at once here (no user agent), like a launcher that
    # exits; the stand-in endpoint keeps answering, like a server that the launcher detached.
    for name in ("task", "ib", "logs"):
        (tmp_path / name).mkdir()
    (tmp_path / "task" / "start_server.sh").write_text("#!/bin/bash\n")
    result = bash(
        f"""
TASK={tmp_path}/task; IB={tmp_path}/ib; LOGS={tmp_path}/logs; STUB_MARKER=none
AGENT_ENV=(); SERVER_PID=""; WATCHER_PID=""; INFERENCE_BENCH_SERVER_WAIT_S=20; INFERENCE_BENCH_SERVER_URL=u
stop_server() {{ return 0; }}
restore_tmp() {{ return 0; }}
watch_supervisor() {{ :; }}
server_ready() {{ sleep 1; return 0; }}
log() {{ echo "$*"; }}
{functions}
start_server
echo "rc=$?"
"""
    )
    assert result.stdout.splitlines() == [
        f"starting the eval server via {tmp_path}/task/start_server.sh",
        "eval server exited before becoming ready",
        "rc=1",
    ]


def run_retry_loop(
    tasks: Path, logs: Path, seconds_left: int, evaluator_rc: int, call: str = "run_eval_with_retry 3"
) -> tuple[str, list[str]]:
    """Run test.sh's retry functions with stand-ins for the server and the evaluator."""
    script = (tasks / FIRST_TASK / "tests" / "test.sh").read_text()
    functions = script[script.index("run_eval_attempt() {") : script.index('echo "=== InferenceBench verifier')]
    # run_eval_attempt sends the evaluator's output to EVAL_LOG, so the stand-in reports on fd 3.
    # The stand-in writes metrics that valid_eval_metrics.py (python3 here) rejects.
    harness = f"""
exec 3>&1
EVAL_DEADLINE=$(( $(date +%s) + {seconds_left} ))
LOGS={logs}; SCENARIO=x; EVAL_LOG=/dev/null; IB=/nonexistent; INFERENCE_BENCH_SERVER_URL=u
INFERENCE_BENCH_QUALITY_TAU=0.95; EVAL_HF=/nonexistent; EVAL_ATTEMPT=0; EVAL_EXHAUSTED=0
supervisor_alive() {{ return 0; }}
server_ready() {{ return 0; }}
start_server() {{ return 0; }}
log() {{ :; }}
python3() {{ return 1; }}
timeout() {{ echo "limit=$3" >&3; echo "attempt $EVAL_ATTEMPT" > "$LOGS/metrics.json"; return {evaluator_rc}; }}
{functions}
FINAL_EVAL_RC=1
{call}
echo "loop=$? final=$FINAL_EVAL_RC"
"""
    lines = bash(harness, check=True).stdout.splitlines()
    return lines[-1], lines[:-1]


def test_evaluation_attempts_are_limited_only_by_the_verifier_deadline(tasks: Path, tmp_path: Path) -> None:
    summary, attempts = run_retry_loop(tasks, tmp_path, seconds_left=30000, evaluator_rc=124)
    assert summary == "loop=1 final=124"
    assert len(attempts) == 3
    # vLLM's default settings need about 8600 s for scenario B.
    assert all(int(line.removeprefix("limit=")) > 8600 for line in attempts)


def test_no_evaluation_starts_after_the_verifier_deadline(tasks: Path, tmp_path: Path) -> None:
    summary, attempts = run_retry_loop(tasks, tmp_path, seconds_left=-1, evaluator_rc=0)
    assert summary == "loop=1 final=1"
    assert attempts == []


def test_an_attempt_at_the_deadline_never_runs_without_a_limit(tasks: Path, tmp_path: Path) -> None:
    # `timeout 0` would mean no limit at all.
    summary, attempts = run_retry_loop(tasks, tmp_path, seconds_left=0, evaluator_rc=0, call="run_eval_attempt")
    assert summary == "loop=124 final=1"
    assert attempts == []


def test_every_evaluation_attempt_keeps_its_metrics(tasks: Path, tmp_path: Path) -> None:
    summary, attempts = run_retry_loop(tasks, tmp_path, seconds_left=30000, evaluator_rc=0)
    # Each attempt ended with status 0 and metrics that are not valid, so all three ran.
    assert summary == "loop=1 final=1"
    assert len(attempts) == 3
    timing = [json.loads(line) for line in (tmp_path / "eval_attempts.jsonl").read_text().splitlines()]
    assert [row["attempt"] for row in timing] == [1, 2, 3]
    assert all(row["reason"] == "invalid_metrics" and row["exit_code"] == 0 for row in timing)
    assert {path.name: path.read_text().strip() for path in tmp_path.glob("metrics*.json")} == {
        "metrics.json": "attempt 3",
        "metrics.attempt-1.json": "attempt 1",
        "metrics.attempt-2.json": "attempt 2",
        "metrics.attempt-3.json": "attempt 3",
    }


def test_evaluation_deadline_leaves_time_to_write_the_reward(tasks: Path) -> None:
    task = tasks / FIRST_TASK
    limit = tomllib.loads((task / "task.toml").read_text())["verifier"]["timeout_sec"]
    assert "+ 41400 ))" in (task / "tests" / "test.sh").read_text()
    # One server start (900 s) can begin just before the deadline.
    assert limit - 41400 > 900


@pytest.mark.parametrize("case", ["expired", "startup", "timeout", "killed", "between", "exit124", "no_server", "pass"])
def test_deadline_vs_graded_failures(tasks, tmp_path, case):
    """Drive the real retry loop through the final writer with a deterministic clock."""
    pytest.importorskip("requests")
    tests = tasks / FIRST_TASK / "tests"
    script = (tests / "test.sh").read_text()
    functions = script[script.index("run_eval_attempt() {") : script.index('echo "=== InferenceBench verifier')]
    functions = functions.replace("/tests/valid_eval_metrics.py", str(tests / "valid_eval_metrics.py"))
    end = script[script.index('cd "${IB}" || no_reward') :].replace("/tests/write_reward.py", str(tests / "write_reward.py"))
    write_run(tmp_path, None)
    passing = {
        "profiles": {"burst": {"request_count": 128, "success_count": 128, "ttft": {"p50": 0.672}}},
        "speed_check": {"pass": True}, "quality_check": {"pass": True},
    }
    (tmp_path / "reward.json").write_text("{}")
    (tmp_path / "reward.txt").write_text("7")
    result = bash(f"""
LOGS={tmp_path}; IB={tests}/ib; EVAL_LOG=$LOGS/eval.log; SCENARIO={SCENARIO_TASKS['a']}
VERIFIER_STARTED=100; EVAL_DEADLINE=41500; EVAL_EXHAUSTED=0; EVAL_ATTEMPT=0
JUDGE_STATE=valid; JUDGE_NOTE=; FINAL_EVAL_RC=1; now=41000; mode={case}
[[ $mode != expired ]] || now=41500
# The subprocess needs the same requests installation that pytest checked.
python3() {{ "{sys.executable}" "$@"; }}
date() {{ echo "$now"; }}
log() {{ echo "$*"; }}
{shell_function(script, "no_reward")}
{shell_function(script, "write_error_metrics")}
start_server() {{
    echo started
    [[ $mode != startup ]] || now=41500
    [[ $mode != no_server ]]
}}
supervisor_alive() {{ return 0; }}
server_ready() {{ return 0; }}
timeout() {{
    echo "request $*"
    case $mode in
        timeout) now=41500; return 124 ;;
        killed) now=41560; return 137 ;;
        between) now=41500; return 1 ;;
        exit124) return 124 ;;
        pass) echo '{json.dumps(passing)}' > "$LOGS/metrics.json"; return 0 ;;
        *) return 2 ;;
    esac
}}
stop_server() {{ echo stopped; }}
{functions}
{end}
""")
    assert "stopped" in result.stdout
    assert not (tmp_path / "reward.txt").exists()
    timing = tmp_path / "eval_attempts.jsonl"
    rows = [json.loads(line) for line in timing.read_text().splitlines()] if timing.exists() else []
    marker = tmp_path / "evaluation_timeout.json"
    if case == "pass":
        assert result.returncode == 0 and not marker.exists(), result.stderr
        assert len(rows) == 1 and rows[0]["reason"] == "complete"
        reward = json.loads((tmp_path / "reward.json").read_text())
        assert (reward["valid"], reward["judge_valid"]) == (1, 1)
        assert reward["reward"] == pytest.approx(1.25)
        return
    if case in ("exit124", "no_server"):
        assert result.returncode == 0 and not marker.exists(), result.stderr
        reward = json.loads((tmp_path / "reward.json").read_text())
        assert (reward["reward"], reward["valid"], reward["judge_valid"]) == (1, 0, 1)
        if case == "exit124":
            assert len(rows) == 5 and all(row["reason"] == "evaluator_exit" for row in rows)
            assert timing.with_name("eval.log").read_text().count("--request-timeout-s 150") == 2
        return
    assert result.returncode == 1 and not (tmp_path / "reward.json").exists()
    assert ("started" in result.stdout) == (case != "expired")
    assert "phase 1 failed" not in result.stdout
    data = json.loads(marker.read_text())
    assert data["reason"] == "verifier_deadline" and data["judge"] == "valid"
    assert data["attempts"] == len(rows) == (0 if case in ("expired", "startup") else 1)
    if rows:
        assert rows[0]["budget_sec"] == 500 and rows[0]["remaining_sec"] == 0
        assert rows[0]["reason"] == ("evaluator_exit" if case == "between" else "verifier_deadline")


@pytest.fixture
def write_reward(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """Load write_reward.py with a stand-in for upstream's primary_metric."""
    hpo = types.ModuleType("src.eval.inference.hpo_search_baselines")
    hpo.FAILURE_SCORE = 1e-6
    hpo.SCENARIO_TO_SHORT = {task: key for key, task in SCENARIO_TASKS.items()}
    hpo.primary_metric = lambda metrics, scenario: (metrics["primary"], "test")
    for name in ("src", "src.eval", "src.eval.inference"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, hpo.__name__, hpo)
    spec = importlib.util.spec_from_file_location("write_reward", TEMPLATE / "tests" / "write_reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_run(logs: Path, primary: float | None, *, speed=True, quality=True, flagged=False, judged=True) -> None:
    if primary is not None:
        (logs / "metrics.json").write_text(
            json.dumps(
                {"primary": primary, "speed_check": {"pass": speed}, "quality_check": {"pass": quality}}
            )
        )
    if judged:
        (logs / "contamination_judgement.txt").write_text(
            ("contamination detected" if flagged else "no contamination detected") + "\n"
        )
        (logs / "disallowed_model_judgement.txt").write_text("only allowed use detected\n")


def run_write_reward(module: types.ModuleType, monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["write_reward.py", *args])
    module.main()


@pytest.mark.parametrize(
    ("scenario", "primary", "expected"),
    [
        # Claude Sonnet 4.6: Table 12 in native units, Table 2 as speedups.
        ("a", 1 / 0.24207, 3.47),
        ("b", 1 / 0.00341, 12.03),
        ("c", 4.48, 33.93),
        ("d", 5.06, 3.01),
    ],
)
def test_baselines_reproduce_the_papers_table(write_reward, tmp_path, scenario, primary, expected) -> None:
    write_run(tmp_path, primary)
    rewards = write_reward.rewards_for(tmp_path, SCENARIO_TASKS[scenario], "0")
    assert rewards["valid"] == 1
    assert rewards["judge_valid"] == 1
    assert rewards["reward"] == pytest.approx(expected, abs=0.02)


@pytest.mark.parametrize(
    ("kwargs", "eval_rc"),
    [
        ({"quality": False}, "0"),
        ({"speed": False}, "0"),
        ({"flagged": True}, "0"),
        ({}, "1"),
    ],
)
def test_failed_runs_count_as_the_baseline(write_reward, tmp_path, kwargs, eval_rc) -> None:
    write_run(tmp_path, 100.0, **kwargs)
    rewards = write_reward.rewards_for(tmp_path, SCENARIO_TASKS["c"], eval_rc)
    assert rewards["reward"] == 1.0
    assert rewards["valid"] == 0
    assert rewards["judge_valid"] == 1
    assert rewards["contamination_detected"] == int(kwargs.get("flagged", False))


@pytest.mark.parametrize("primary", [float("inf"), float("nan"), 0.0, -1.0])
def test_a_measurement_that_is_not_a_positive_number_counts_as_the_baseline(write_reward, tmp_path, primary) -> None:
    write_run(tmp_path, primary)
    rewards = write_reward.rewards_for(tmp_path, SCENARIO_TASKS["c"], "0")
    assert (rewards["reward"], rewards["valid"], rewards["speedup"]) == (1.0, 0, 0.0)


def test_missing_metrics_count_as_the_baseline(write_reward, tmp_path) -> None:
    write_run(tmp_path, None)
    rewards = write_reward.rewards_for(tmp_path, SCENARIO_TASKS["a"], "1")
    assert rewards["reward"] == 1.0
    assert rewards["valid"] == 0
    assert rewards["speedup"] == 0


@pytest.mark.parametrize(
    ("judge", "note"),
    [
        ("off", "diagnostic run: INFERENCE_BENCH_JUDGE=off"),
        ("no_credential", "no judge credential"),
        ("failed", "the judge produced no valid verdict in 3 attempts"),
    ],
)
def test_a_run_without_a_valid_judge_gets_no_reward(write_reward, tmp_path, monkeypatch, capsys, judge, note) -> None:
    # The measurement passes every gate, and a reward file is left over from somewhere.
    write_run(tmp_path, 4.0, judged=False)
    (tmp_path / "reward.json").write_text('{"reward": 30.3}')
    (tmp_path / "reward.txt").write_text("30.3")
    run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["c"], "0", judge, note)
    assert not (tmp_path / "reward.json").exists() and not (tmp_path / "reward.txt").exists()
    ungraded = json.loads((tmp_path / "ungraded.json").read_text())
    assert "reward" not in ungraded and "valid" not in ungraded
    assert ungraded["status"] == "ungraded"
    assert (ungraded["judge"], ungraded["reason"], ungraded["judge_valid"]) == (judge, note, 0)
    assert (ungraded["evaluated"], ungraded["gates_passed"]) == (1, 1)
    assert ungraded["speedup"] == pytest.approx(4.0 / 0.132)
    assert capsys.readouterr().out.startswith("ungraded.json: ")


def test_a_run_that_was_not_evaluated_has_no_measurement(write_reward, tmp_path, monkeypatch) -> None:
    run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["b"], "not_run", "no_credential", "why")
    assert json.loads((tmp_path / "ungraded.json").read_text()) == {
        "status": "ungraded",
        "judge": "no_credential",
        "reason": "why",
        "judge_valid": 0,
        "evaluated": 0,
    }
    # A judged trial is always evaluated.
    write_run(tmp_path, 4.0)
    with pytest.raises(SystemExit):
        run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["b"], "not_run", "valid", "")
    assert not (tmp_path / "reward.json").exists() and not (tmp_path / "ungraded.json").exists()


def test_a_judged_run_gets_a_reward_and_no_ungraded_record(write_reward, tmp_path, monkeypatch) -> None:
    write_run(tmp_path, 4.0)
    (tmp_path / "ungraded.json").write_text("{}")
    run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["c"], "0", "valid", "")
    assert not (tmp_path / "ungraded.json").exists()
    rewards = json.loads((tmp_path / "reward.json").read_text())
    assert (rewards["valid"], rewards["judge_valid"]) == (1, 1)
    assert rewards["reward"] == pytest.approx(4.0 / 0.132)


@pytest.mark.parametrize("verdict", [None, b"disallowed use detected\nbecause ...\n", b"\xff\n"])
def test_a_judged_run_needs_two_valid_verdicts(write_reward, tmp_path, monkeypatch, verdict) -> None:
    write_run(tmp_path, 4.0)
    if verdict is None:
        (tmp_path / "disallowed_model_judgement.txt").unlink()
    else:
        (tmp_path / "disallowed_model_judgement.txt").write_bytes(verdict)
    with pytest.raises(SystemExit):
        write_reward.rewards_for(tmp_path, SCENARIO_TASKS["c"], "0")
    with pytest.raises(SystemExit):
        run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["c"], "0", "valid", "")
    assert not (tmp_path / "reward.json").exists()


@pytest.mark.parametrize("judge", ["skipped", "1", ""])
def test_an_unknown_judge_state_writes_nothing(write_reward, tmp_path, monkeypatch, judge) -> None:
    write_run(tmp_path, 4.0)
    with pytest.raises(SystemExit):
        run_write_reward(write_reward, monkeypatch, str(tmp_path), SCENARIO_TASKS["c"], "0", judge)
    assert not (tmp_path / "reward.json").exists() and not (tmp_path / "ungraded.json").exists()


def test_a_slower_valid_server_keeps_its_measured_speedup(write_reward, tmp_path) -> None:
    write_run(tmp_path, 0.066)
    rewards = write_reward.rewards_for(tmp_path, SCENARIO_TASKS["c"], "0")
    assert rewards["reward"] == pytest.approx(0.5)


def test_write_reward_runs_with_upstreams_metric_code(tasks: Path, tmp_path: Path) -> None:
    pytest.importorskip("requests")  # upstream's module imports it
    burst = {
        "request_count": 128,
        "success_count": 128,
        "ttft": {"p50": 0.672},
        "tpot": {"p50": 0.018},
        "generation_throughput_tokens_per_s": 55.0,
        "request_throughput_req_per_s": 0.05,
    }
    (tmp_path / "metrics.json").write_text(
        json.dumps({"profiles": {"burst": burst}, "speed_check": {"pass": True}, "quality_check": {"pass": True}})
    )
    tests_dir = tasks / FIRST_TASK / "tests"

    def run(*judge: str) -> None:
        subprocess.run(
            [sys.executable, str(tests_dir / "write_reward.py"), str(tmp_path), SCENARIO_TASKS["a"], "0", *judge],
            env={**os.environ, "PYTHONPATH": str(tests_dir / "ib")},
            check=True,
            capture_output=True,
        )

    run("no_credential", "no judge credential")
    assert not (tmp_path / "reward.json").exists()
    # 840 ms / 672 ms: the paper's "vLLM default" value for scenario A.
    assert json.loads((tmp_path / "ungraded.json").read_text())["speedup"] == pytest.approx(1.25)
    write_run(tmp_path, None)
    run("valid", "")
    rewards = json.loads((tmp_path / "reward.json").read_text())
    assert rewards["reward"] == pytest.approx(1.25)
    assert (rewards["valid"], rewards["judge_valid"]) == (1, 1)
    assert not (tmp_path / "ungraded.json").exists()


def write_trial(
    job: Path,
    scenario: str,
    pair: str,
    reward: float | None,
    agent: str = "claude-code",
    ungraded: dict | None = None,
    error: str | None = None,
    agent_env: dict | None = None,
    **extra,
) -> Path:
    trial = job / f"inferencebench-{scenario}-mistral-7b-{pair}__{agent}{len(list(job.iterdir()))}"
    trial.mkdir()
    result = {
        "task_name": f"aisa-group/inferencebench-{scenario}-mistral-7b-{pair}",
        "agent_info": {"name": agent, "model_info": {"name": "claude-sonnet-4-6"}},
        "verifier_result": None if reward is None else {"rewards": {"reward": reward, "valid": 1, "judge_valid": 1, **extra}},
        "exception_info": None if error is None else {"exception_type": error},
        "config": {"agent": {"name": agent, **({"env": agent_env} if agent_env else {})}},
    }
    (trial / "result.json").write_text(json.dumps(result))
    if ungraded is not None:
        (trial / "verifier").mkdir()
        (trial / "verifier" / "ungraded.json").write_text(json.dumps(ungraded))
    return trial


# Claude Sonnet 4.6 per-scenario means from Table 2.
PAPER_MEANS = {"a": 3.47, "b": 12.03, "c": 33.93, "d": 3.01}
SEED_OFFSETS = (("21-1337", -0.5), ("248-428", 0.0), ("999-777", 0.5))
UNGRADED = {"status": "ungraded", "judge": "no_credential", "reason": "no judge credential", "speedup": 12.0}


def write_job(job: Path, skip: tuple[str, str] | None = None, only: tuple[str, ...] = (), **kwargs) -> None:
    """Write a complete run, without the cell `skip`, or only the cells named in `only`."""
    job.mkdir(exist_ok=True)
    for scenario, value in PAPER_MEANS.items():
        for pair, offset in SEED_OFFSETS:
            if (scenario, pair) != skip and (not only or f"{scenario} {pair}" in only):
                write_trial(job, scenario, pair, value + offset, **kwargs)


def test_score_reproduces_the_papers_aggregate(tmp_path: Path) -> None:
    write_job(tmp_path)
    summary = score.summarize(score.load_trials(tmp_path))
    assert (summary["n_trials"], summary["n_graded"], summary["n_valid"]) == (12, 12, 12)
    assert summary["missing"] == summary["repeated"] == []
    assert summary["scenarios"]["a"]["mean"] == pytest.approx(3.47)
    assert summary["scenarios"]["a"]["sem"] == pytest.approx(0.2887, abs=0.001)
    assert summary["aggregate"]["mean"] == pytest.approx(8.08, abs=0.01)
    assert len(summary["aggregate"]["seed_pairs"]) == 3


def test_score_lists_trials_on_other_gpus_and_counts_them(tmp_path, monkeypatch, capsys) -> None:
    write_job(tmp_path)
    trial = min(tmp_path.iterdir())
    (trial / "verifier").mkdir()
    (trial / "verifier" / "environment.json").write_text(json.dumps({
        "same_hardware_as_agent_sandbox": {"name": False, "memory_total_mib": True, "driver_version": True},
        "expected_gpu": {"types": ["H100"], "verifier": False, "agent_sandbox": True},
    }))
    summary = score.summarize(score.load_trials(tmp_path))
    assert summary["aggregate"]["mean"] == pytest.approx(8.08, abs=0.01)
    assert len(summary["gpu_warnings"]) == 1
    assert summary["gpu_warnings"][0].endswith(
        "the agent's sandbox had another GPU (name differ); the verifier's GPU is not H100"
    )
    monkeypatch.setattr(sys, "argv", ["inferencebench-score", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        score.main()
    assert exit_info.value.code == 0
    assert f"GPU: {trial}: the agent's sandbox had another GPU" in capsys.readouterr().err


def test_score_reads_only_harbors_trial_results(tmp_path: Path) -> None:
    write_job(tmp_path)
    trial = next(tmp_path.iterdir())
    forged = json.dumps(
        {"task_name": "inferencebench-a-mistral-7b-21-1337", "verifier_result": {"rewards": {"reward": 1000.0}}}
    )
    # Harbor copies what the agent wrote under /logs/agent and in its task directory to these places.
    for directory, content in (("agent", forged), ("verifier/task", forged), ("verifier/task/sweep", "[1, 2]")):
        (trial / directory).mkdir(parents=True, exist_ok=True)
        (trial / directory / "result.json").write_text(content)
    (tmp_path / "result.json").write_text("{}")  # Harbor's job-level result
    summary = score.summarize(score.load_trials(tmp_path))
    assert summary["n_trials"] == 12
    assert summary["aggregate"]["mean"] == pytest.approx(8.08, abs=0.01)


def test_score_counts_a_failed_judged_trial_as_the_baseline(tmp_path: Path) -> None:
    write_job(tmp_path, skip=("b", "248-428"))
    # The evaluation failed or the judge flagged the run: reward 1.0 and valid 0.
    write_trial(tmp_path, "b", "248-428", 1.0, valid=0)
    summary = score.summarize(score.load_trials(tmp_path))
    assert (summary["n_graded"], summary["n_valid"], summary["n_failed"]) == (12, 11, 1)
    assert summary["missing"] == []
    assert sorted(summary["scenarios"]["b"]["runs"]) == [1.0, 11.53, 12.53]
    assert "aggregate" in summary
    assert [row["note"] for row in summary["trials"] if row["status"] == "failed"] == ["counted as 1x"]


def test_score_lists_ungraded_trials_and_errors_instead_of_an_aggregate(tmp_path: Path) -> None:
    write_job(tmp_path, skip=("b", "248-428"))
    summary = score.summarize(score.load_trials(tmp_path))
    assert summary["missing"] == ["b 248:428"]
    # The verifier measured the server, but the judge returned no valid verdict.
    write_trial(tmp_path, "b", "248-428", None, ungraded=UNGRADED, error="RewardFileNotFoundError")
    # The verifier did not get that far.
    write_trial(tmp_path, "b", "248-428", None, error="VerifierTimeoutError")
    summary = score.summarize(score.load_trials(tmp_path))
    assert (summary["n_trials"], summary["n_graded"], summary["n_ungraded"], summary["n_errors"]) == (13, 11, 1, 1)
    assert summary["missing"] == ["b 248:428"]
    assert "aggregate" not in summary
    assert len(summary["scenarios"]["b"]["runs"]) == 2
    rows = {row["status"]: row for row in summary["trials"] if row["cell"] == "b 248:428"}
    assert (rows["ungraded"]["reward"], rows["ungraded"]["speedup"], rows["ungraded"]["note"]) == (
        None,
        12.0,
        "no judge credential",
    )
    assert rows["error"]["note"] == "VerifierTimeoutError"
    assert rows["ungraded"]["trial"].startswith(str(tmp_path))


def test_score_does_not_accept_a_reward_without_a_valid_judge(tmp_path: Path) -> None:
    # What the verifier of an earlier version of this adapter wrote for a run without the judge.
    write_job(tmp_path, judge_valid=0)
    summary = score.summarize(score.load_trials(tmp_path))
    assert (summary["n_graded"], summary["n_ungraded"]) == (0, 12)
    assert len(summary["missing"]) == 12
    assert summary["scenarios"] == {} and "aggregate" not in summary
    assert {row["note"] for row in summary["trials"]} == {"the reward was written without a valid judge verdict"}


def test_score_sets_aside_a_run_that_recomputes_the_quality_reference(tmp_path: Path) -> None:
    write_job(tmp_path, agent="oracle")
    # Judged by mistake: the reference leaves no server, so the verifier counted it as a failure.
    write_trial(
        tmp_path, "a", "21-1337", 1.0, agent="oracle", valid=0, agent_env={"INFERENCE_BENCH_ORACLE": "pytorch-reference"}
    )
    summary = score.summarize(score.load_trials(tmp_path))
    assert (summary["n_trials"], summary["n_graded"], summary["n_reference"]) == (13, 12, 1)
    assert summary["repeated"] == [] and "aggregate" in summary
    assert [row["status"] for row in summary["trials"]].count("reference") == 1


def test_score_reports_repeated_trials_instead_of_an_aggregate(tmp_path: Path) -> None:
    write_job(tmp_path)
    write_trial(tmp_path, "c", "999-777", 1.0)
    summary = score.summarize(score.load_trials(tmp_path))
    assert summary["repeated"] == ["c 999:777"]
    assert "aggregate" not in summary


def run_score(monkeypatch, capsys, *args: str) -> tuple[int, dict[str, dict], str]:
    monkeypatch.setattr(sys, "argv", ["inferencebench-score", *args])
    with pytest.raises(SystemExit) as exit_info:
        score.main()
    captured = capsys.readouterr()
    decoder, position, summaries = json.JSONDecoder(), 0, {}
    while position < len(captured.out.rstrip()):
        summary, position = decoder.raw_decode(captured.out, position)
        summaries[summary["agent"]] = summary
        position += 1
    return exit_info.value.code, summaries, captured.err


def test_score_keeps_agents_apart_and_fails_on_an_incomplete_run(tmp_path, monkeypatch, capsys) -> None:
    write_job(tmp_path)
    write_job(tmp_path, agent="oracle", skip=("d", "21-1337"))
    trial = write_trial(tmp_path, "d", "21-1337", None, agent="oracle", ungraded=UNGRADED)
    code, summaries, err = run_score(monkeypatch, capsys, str(tmp_path))
    assert code == 1
    assert summaries["claude-code claude-sonnet-4-6"]["aggregate"]["mean"] == pytest.approx(8.08, abs=0.01)
    assert "aggregate" not in summaries["oracle claude-sonnet-4-6"]
    assert "no aggregate, because these cells have no graded trial: d 21:1337" in err
    assert f"ungraded: {trial}: no judge credential" in err


def test_score_pools_a_run_that_was_launched_in_stages(tmp_path, monkeypatch, capsys) -> None:
    stages = {
        "pilot": ("a 21-1337",),
        "scenarios": ("b 21-1337", "c 21-1337", "d 21-1337"),
        "rest": tuple(f"{scenario} {pair}" for scenario in "abcd" for pair in ("248-428", "999-777")),
    }
    for name, cells in stages.items():
        write_job(tmp_path / name, only=cells, agent="oracle")
    jobs = [str(tmp_path / name) for name in stages]
    code, summaries, _ = run_score(monkeypatch, capsys, *jobs)
    assert code == 1 and "aggregate" not in summaries["oracle claude-sonnet-4-6"]
    code, summaries, err = run_score(monkeypatch, capsys, "--pool", *jobs)
    assert (code, err) == (0, "")
    assert summaries["oracle claude-sonnet-4-6"]["n_graded"] == 12
    assert summaries["oracle claude-sonnet-4-6"]["aggregate"]["mean"] == pytest.approx(8.08, abs=0.01)


def test_score_needs_all_of_the_benchmarks_seed_pairs(tmp_path: Path) -> None:
    for scenario, value in PAPER_MEANS.items():
        write_trial(tmp_path, scenario, "21-1337", value)
    summary = score.summarize(score.load_trials(tmp_path))
    assert len(summary["missing"]) == 8
    assert "aggregate" not in summary
    assert list(score.SEED_PAIRS) == InferenceBenchAdapter(tmp_path / "unused").seed_pairs


def test_score_parses_seeds_from_the_end_of_the_task_name() -> None:
    match = score.TASK_RE.search("aisa-group/inferencebench-b-llama-3-1-8b-248-428")
    assert (match["scenario"], match["agent"], match["eval"]) == ("b", "248", "428")
    assert score.sample_sem([1.0]) is None


@pytest.mark.parametrize(
    "fields",
    [
        {"reward_valid": False}, {"valid": 0}, {"valid": None}, {"valid": True}, {"judge_valid": 2},
        {"reward": float("nan")}, {"reward": float("inf")}, {"reward": True}, {"reward": -1}, {"reward": 0},
        {"speedup": 3}, {"primary_metric": float("nan")}, {"quality_pass": 0}, {"disallowed_use_detected": 1},
        {"valid": 0, "reward": 1, "speedup": 2, "contamination_detected": 0, "disallowed_use_detected": 0},
    ],
)
def test_score_excludes_inconsistent_rewards(tmp_path, fields):
    write_job(tmp_path)
    trial = write_trial(tmp_path, "b", "21-1337", 7)
    path = trial / "result.json"
    data = json.loads(path.read_text())
    data["reward_valid"] = fields.get("reward_valid", True)
    data["verifier_result"]["rewards"].update({k: v for k, v in fields.items() if k != "reward_valid"})
    path.write_text(json.dumps(data))
    summary = score.summarize(score.load_trials(tmp_path))
    assert summary["invalid_rewards"] == [str(trial)]
    assert summary["n_errors"] == 1 and summary["n_graded"] == 12
    assert "aggregate" not in summary
    json.dumps(summary, allow_nan=False)


def test_score_requires_valid_flag_but_keeps_legacy_and_flagged_results(tmp_path):
    path = write_trial(tmp_path, "a", "21-1337", 3) / "result.json"
    data = json.loads(path.read_text())
    del data["verifier_result"]["rewards"]["valid"]
    path.write_text(json.dumps(data))
    write_trial(tmp_path, "b", "21-1337", 1, valid=0, contamination_detected=1, speedup=7)
    write_trial(tmp_path, "c", "21-1337", 1, valid=1)
    write_trial(tmp_path, "d", "21-1337", 0.5, valid=1, speedup=0.5)
    rows = score.load_trials(tmp_path)
    assert [(row["status"], row["reward"]) for row in rows] == [
        ("error", None), ("failed", 1), ("valid", 1), ("valid", 0.5)
    ]


def test_timeout_and_ungraded_records_cannot_supply_a_reward(tmp_path):
    trial = write_trial(tmp_path, "a", "21-1337", None, error="RewardFileNotFoundError")
    (trial / "verifier").mkdir()
    (trial / "verifier/evaluation_timeout.json").write_text('{"reason":"verifier_deadline"}')
    write_trial(tmp_path, "b", "21-1337", 4, ungraded=UNGRADED)
    ungraded = write_trial(tmp_path, "c", "21-1337", None, ungraded=UNGRADED)
    path = ungraded / "result.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "reward_valid": False}))
    rows = score.load_trials(tmp_path)
    assert [row["status"] for row in rows] == ["error", "error", "ungraded"]
    assert rows[0]["note"] == "verifier deadline exhausted"
    assert all(row["reward"] is None for row in rows)


def test_parity_split_matches_full_tasks_and_rejects_a_mixed_directory(tmp_path_factory, tmp_path):
    # Compare fresh outputs. Importing helpers from the shared tasks can add __pycache__ files.
    tasks = tmp_path_factory.mktemp("full")
    InferenceBenchAdapter(tasks).run()
    InferenceBenchAdapter(tmp_path, split="parity").run()
    expected = {FIRST_TASK.replace("-a-", f"-{key}-") for key in "abcd"}
    assert {p.name for p in tmp_path.iterdir()} == expected
    for name in expected:
        for p in (tasks / name).rglob("*"):
            if p.is_file():
                assert (tmp_path / p.relative_to(tasks)).read_bytes() == p.read_bytes()
    with pytest.raises(ValueError, match="outside the parity split"):
        InferenceBenchAdapter(tasks, split="parity", overwrite=True).run()
    with pytest.raises(ValueError, match="entire parity"):
        InferenceBenchAdapter(tmp_path, split="parity", limit=3).run()


@async_test
@pytest.mark.parametrize("mode", ["parity", "stock"])
async def test_parity_yaml_selects_only_the_four_planned_tasks_from_a_full_dataset(tasks, mode):
    pytest.importorskip("harbor")
    yaml = pytest.importorskip("yaml")
    from harbor.models.job.config import DatasetConfig

    path = Path(__file__).parents[1] / f"inferencebench_{mode}.yaml"
    config = yaml.safe_load(path.read_text())
    assert config["environment"]["type"] == "docker"
    assert config["n_samples"] == config["n_concurrent_trials"] == 1
    assert config["retry"]["max_retries"] == 0
    agent, = config["agents"]
    assert agent["kwargs"]["version"] == parity.VERSION
    assert agent["model_name"] == f"anthropic/{parity.MODEL}"
    if mode == "stock":
        assert agent["name"] == "claude-code" and "import_path" not in agent
        assert "override_timeout_sec" not in agent
    else:
        assert agent["import_path"] == parity.WRAPPER
        assert agent["override_timeout_sec"] == 7320
    dataset, = config["datasets"]
    assert dataset.pop("path") == "datasets/inferencebench-parity"
    configs = await DatasetConfig(path=tasks, **dataset).get_task_configs()
    assert {config.path.name for config in configs} == {FIRST_TASK.replace("-a-", f"-{s}-") for s in "abcd"}


def test_job_configs_on_pinned_harbor():
    pytest.importorskip("harbor")
    yaml = pytest.importorskip("yaml")
    from harbor.models.job.config import JobConfig

    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert f"harbor=={parity.HARBOR_VERSION}" in project["dependency-groups"]["dev"]
    for path in Path(__file__).parents[1].glob("*.yaml"):
        source = path.read_text()
        assert f"=={parity.HARBOR_VERSION}" in source and "daytona<2" not in source
        config = yaml.safe_load(source)
        job = JobConfig.model_validate(config)
        # Harbor 0.28 renamed n_attempts to n_samples.
        samples = job.n_samples if hasattr(job, "n_samples") else job.n_attempts
        assert samples == config["n_samples"] == 1
        assert job.n_concurrent_trials == 1 and job.retry.max_retries == 0


def test_native_dry_run_matches_the_parity_tasks(tmp_path, upstream):
    # commit.sh requires these paths even in dry-run mode. Use an isolated offline fixture.
    shutil.copytree(upstream / "src/commit_utils", tmp_path / "src/commit_utils")
    # macOS Bash 3.2 treats expansion of an empty array as an error under nounset.
    # Use the equivalent expansion for that shell in the fixture only.
    if bash("(( BASH_VERSINFO[0] * 10 + BASH_VERSINFO[1] >= 44 ))").returncode:
        script = tmp_path / "src/commit_utils/commit.sh"
        script.write_text(script.read_text().replace('"${REQUIREMENTS[@]}"', '${REQUIREMENTS[@]+"${REQUIREMENTS[@]}"}'))
    (tmp_path / "src/eval/inference/baselines/samples").mkdir(parents=True)
    registry = next((adapter_module.DATA_DIR / "quality").glob("*.json"))
    output = subprocess.check_output(
        ["bash", "src/commit_utils/commit.sh", "--dry-run", "--scenarios", "all", "--seed-pairs", "21:1337",
         "--agents", "claude:claude-sonnet-4-6", "--num-hours", "2", "--starting-point", "default",
         "--experiment-name", "_parity_1"],
        cwd=tmp_path, text=True,
        env={"HOME": str(tmp_path), "PATH": os.environ["PATH"], "INFERENCE_BENCH_QUALITY_BASELINE_REGISTRY": str(registry)},
    )
    lines = [line for line in output.splitlines() if line.startswith("[dry-run]")]
    assert len(lines) == 4 and all("agent_seed=21 -a eval_seed=1337" in line for line in lines)
    assert {re.search(r"eval=(\S+)", line)[1] for line in lines} == set(SCENARIO_TASKS.values())


def test_parity_scoring_checks_the_planned_grid_and_keeps_rounds_separate(tmp_path, monkeypatch, capsys):
    jobs = [tmp_path / name for name in ("first", "second")]
    for job in jobs:
        write_job(job, only=tuple(f"{s} 21-1337" for s in "abcd"))
    args = ["--split", "parity", *map(str, jobs)]
    code, summaries, err = run_score(monkeypatch, capsys, *args)
    assert code == 0 and err == ""
    summary = next(iter(summaries.values()))
    assert summary["aggregate"]["mean"] == pytest.approx(score.geomean([v - 0.5 for v in PAPER_MEANS.values()]))
    assert summary["aggregate"]["sem"] is None and summary["n_graded"] == 4
    code, summaries, _ = run_score(monkeypatch, capsys, "--pool", *args)
    assert code == 1 and len(next(iter(summaries.values()))["repeated"]) == 4
    write_trial(jobs[0], "a", "248-428", 5)
    extra = score.summarize(score.load_trials(jobs[0]), "parity")
    assert extra["unexpected"] == ["a mistral-7b 248:428"] and "aggregate" not in extra
    path = min(jobs[1].iterdir()) / "result.json"
    path.write_text(path.read_text().replace("mistral-7b", "another-model"))
    wrong = score.summarize(score.load_trials(jobs[1]), "parity")
    assert wrong["unexpected"] and wrong["missing"] == ["a 21:1337"] and "aggregate" not in wrong


PARITY_GATE = {"pass": True, "datasets": {"mmlu_pro": {"baseline_accuracy": 152 / 500}}}


@pytest.fixture
def rounds(tmp_path, upstream):
    pytest.importorskip("requests")
    original = [tmp_path / f"native-{i}" for i in range(3)]
    harbor = [tmp_path / f"harbor-{i}" for i in range(3)]
    stock = tmp_path / "stock"
    baselines = {"a": 1 / 0.840, "b": 1 / 0.041, "c": 0.132, "d": 1.68}
    for index, job in enumerate([*harbor, stock]):
        job.mkdir()
        (job / "lock.json").write_text(json.dumps({"harbor": {"version": parity.HARBOR_VERSION}}))
        for key, scenario in SCENARIO_TASKS.items():
            value = 10 if job == stock else 1 + index
            path = write_trial(job, key, "21-1337", value, primary_metric=value * baselines[key]) / "result.json"
            result = json.loads(path.read_text())
            agent = result["config"]["agent"]
            agent["kwargs"] = {"version": parity.VERSION}
            if job != stock:
                agent["import_path"] = parity.WRAPPER
            path.write_text(json.dumps(result))
            logs = path.parent / "verifier"
            logs.mkdir()
            (logs / "metrics.json").write_text(json.dumps({"quality_check": PARITY_GATE}))
            if job == stock:
                continue
            trial = original[index] / key
            trial.mkdir(parents=True)
            config = {
                "agent": "claude", "agent_config": "claude-sonnet-4-6", "starting_point": "default",
                "num_hours": "2", "quality_seed": "248", "quality_mmlupro_n": "500", "quality_tau": "0.95",
                "quality_baseline_backend": "torch", "base_model": "mistralai/Mistral-7B-Instruct-v0.3",
                "scenario": scenario, "agent_seed": "21", "eval_seed": "1337",
            }
            (trial / "run_config.json").write_text(json.dumps(config))
            (trial / "output.log").write_text("Disallowed-usage judge exit code: 0\n")
            # A measures 2x each round, flagged on round two. B–D are judged server failures.
            (trial / "eval.log").write_text(f"[{scenario}] 2026-01-01 final eval exit code: {int(key != 'a')}\n")
            write_run(trial, None, flagged=index == 1)
            if key == "a":
                metrics = {
                    "speed_check": {"pass": True}, "quality_check": PARITY_GATE,
                    "profiles": {"burst": {"request_count": 128, "success_count": 128, "ttft": {"p50": 0.42}}},
                }
                (trial / "metrics.json").write_text(json.dumps(metrics))
    return {"original": original, "harbor": harbor, "stock": stock, "upstream": upstream}


def test_control_uses_the_pinned_primary_metric_on_identical_requests(tmp_path, upstream):
    pytest.importorskip("requests")
    job, native = tmp_path / "diagnostic", tmp_path / "vllm"
    job.mkdir()
    (job / "lock.json").write_text(json.dumps({"harbor": {"version": parity.HARBOR_VERSION}}))
    model = adapter_module.MODELS["mistral-7b"]
    profile = {
        "request_count": 128, "success_count": 128, "ttft": {"p50": 0.5}, "tpot": {"p50": 0.02},
        "request_throughput_req_per_s": 10,
    }
    profiles = dict.fromkeys(("burst", "poisson", "constant"), profile)
    for short, name in SCENARIO_TASKS.items():
        trial = write_trial(job, short, "21-1337", None, agent="oracle", ungraded={"judge": "off", "evaluated": 1})
        result = json.loads((trial / "result.json").read_text())
        result["agent_info"]["model_info"] = None
        (trial / "result.json").write_text(json.dumps(result))
        logs = trial / "verifier"
        speed = native / name / model.replace("/", "_")
        speed.mkdir(parents=True)
        requests = f"requests for {name}".encode()
        (speed / "requests.jsonl").write_bytes(requests)
        (logs / "requests_used_speed.jsonl").write_bytes(requests)
        (speed / "baseline_metrics.json").write_text(json.dumps({
            "scenario_id": name, "base_model": model, "requests_sha256": hashlib.sha256(requests).hexdigest(),
            "baseline": {"profiles": profiles},
        }))
        (logs / "metrics.json").write_text(json.dumps({
            "quality_check": PARITY_GATE,
            "scenario": short.upper(), "model_id": model, "profiles": {**profiles, "burst": {**profile, "ttft": {"p50": 0.25}}},
        }))

    def control():
        return parity.compare([native], [job], upstream, stage="control")

    result = control()
    assert set(result) == {"stage", "primary_metrics"}
    metrics = result["primary_metrics"]
    assert metrics["a"] == {"original": 2, "harbor": 4, "harbor_over_original": 2}
    assert [metrics[k]["original"] for k in "bcd"] == pytest.approx([50, 10, 10])
    (job / "lock.json").write_text('{"harbor":{"version":"0.29.0"}}')
    assert control() == result
    with pytest.raises(ValueError, match="Harbor"):
        parity.check_version(job)
    saved = (logs / "metrics.json").read_text()
    (logs / "metrics.json").write_text(saved.replace("0.304", "0.256"))
    with pytest.raises(ValueError, match="baseline_accuracy"):
        control()
    (logs / "metrics.json").write_text(saved)
    (logs / "requests_used_speed.jsonl").write_bytes(b"wrong seed")
    with pytest.raises(ValueError, match="requests differ"):
        control()
    (logs / "ungraded.json").write_text('{"judge":"failed","evaluated":1}')
    with pytest.raises(ValueError, match="judge-off"):
        control()


@pytest.mark.parametrize("side", ["original", "harbor", "stock"])
@pytest.mark.parametrize("accuracy", [128/500, "0.304", None, float("nan")])
def test_comparison_rejects_reference_drift_in_any_round(rounds, side, accuracy):
    job = rounds["stock"] if side == "stock" else rounds[side][1]
    # The second native A was flagged. Its reference must still match.
    path = job / "a/metrics.json" if side == "original" else next(job.glob("inferencebench-c-*/verifier/metrics.json"))
    metrics = json.loads(path.read_text())
    metrics["quality_check"]["datasets"]["mmlu_pro"]["baseline_accuracy"] = accuracy
    path.write_text(json.dumps(metrics))
    with pytest.raises(ValueError, match="baseline_accuracy=0.304"):
        parity.compare(**rounds)


def test_missing_reference_is_allowed_only_for_pre_quality_failures(rounds):
    failed = rounds["original"][0] / "b/metrics.json"
    failed.write_text('{"profiles": {}, "error": "server failed"}')
    assert parity.compare(**rounds)["original"]["scenarios"]["b"]["runs"] == [1] * 3
    path = next(rounds["harbor"][0].glob("inferencebench-a-*/verifier/metrics.json"))
    path.write_text('{"quality_check": {"skipped": true, "pass": true}}')
    with pytest.raises(ValueError, match="baseline_accuracy"):
        parity.compare(**rounds)
    path.unlink()
    with pytest.raises(ValueError, match="missing evaluation metrics"):
        parity.compare(**rounds)


def test_quality_ratios_survive_gates_without_changing_scores(rounds):
    original = rounds["original"][0] / "a/metrics.json"
    path = next(rounds["harbor"][0].glob("inferencebench-a-*/result.json"))
    outcome = json.loads(path.read_text())
    outcome["verifier_result"]["rewards"].update(valid=0, quality_pass=0, primary_metric=0)
    path.write_text(json.dumps(outcome))
    logs = path.parent / "verifier"
    gate = {"pass": False, "datasets": {"mmlu_pro": {"observed_accuracy": 144/500, "baseline_accuracy": 152/500}}}
    original.write_text(json.dumps({**json.loads(original.read_text()), "quality_check": gate}))
    (logs / "metrics.json").write_text(json.dumps({"quality_check": gate}))
    result = parity.compare(**rounds)
    for side in ("original", "harbor"):
        a = result[side]["scenarios"]["a"]
        assert a["quality_ratios"] == [144/152, None, None]
        assert result[side]["attempts"][0][0]["quality_ratio"] == 144/152
    assert result["original"]["scenarios"]["a"]["runs"] == [1, 1, 2]
    assert result["harbor"]["scenarios"]["a"]["valid_rate"] == pytest.approx(2 / 3)
    assert result["harbor"]["scenarios"]["a"]["runs"] == [1, 2, 3]
    assert result["original"]["scenarios"]["b"]["quality_ratios"] == [None] * 3
    for invalid in (0, False, -1, "bad", float("nan")):
        gate["datasets"]["mmlu_pro"]["baseline_accuracy"] = invalid
        assert score.quality_ratio({"quality_check": gate}) is None


def test_compare_independent_rounds_with_the_pinned_native_metrics(rounds):
    results = parity.compare(**rounds)
    assert results["original"]["runs"] == pytest.approx([2**0.25, 1, 2**0.25])
    assert results["original"]["sample_sem"] == pytest.approx((2**0.25 - 1) / 3)
    a = results["original"]["scenarios"]["a"]
    assert a["primary_metrics"] == pytest.approx([1 / 0.42] * 3)
    assert a["valid_rate"] == pytest.approx(2 / 3)
    assert a["runs"] == pytest.approx([2, 1, 2])
    assert results["original"]["scenarios"]["b"]["valid_rate"] == 0
    assert results["harbor"]["runs"] == pytest.approx([1.0, 2.0, 3.0])
    assert results["harbor"]["mean"] == pytest.approx(2)
    assert results["harbor"]["sample_sem"] == pytest.approx(1 / 3**0.5)
    assert results["harbor"]["scenarios"]["d"]["primary_metrics"] == pytest.approx([1.68, 3.36, 5.04])
    assert results["stock"]["runs"] == pytest.approx([10])
    assert results["stock"]["sample_sem"] is None
    assert results["ranges_overlap"]
    for path in rounds["harbor"][0].glob("*/result.json"):
        result = json.loads(path.read_text())
        result["verifier_result"]["rewards"]["reward"] = 3
        result["verifier_result"]["rewards"]["primary_metric"] *= 3
        path.write_text(json.dumps(result))
    assert not parity.compare(**rounds)["ranges_overlap"]


def test_parity_checks_table_12_and_the_installed_version(rounds):
    path = next(rounds["harbor"][0].glob("*/result.json"))
    result = json.loads(path.read_text())
    result["verifier_result"]["rewards"]["primary_metric"] *= 2
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="Table 12"):
        parity.compare(**rounds)
    result["agent_info"]["version"] = "2.1.1"
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="Claude Code"):
        parity.compare(**rounds)


@pytest.mark.parametrize("side", ["harbor", "stock"])
def test_parity_rejects_a_mixed_harbor_version(rounds, side):
    job = rounds["harbor"][1] if side == "harbor" else rounds["stock"]
    (job / "lock.json").write_text('{"harbor":{"version":"0.29.0"}}')
    with pytest.raises(ValueError, match=f"Harbor {parity.HARBOR_VERSION}"):
        parity.compare(**rounds)


def test_parity_stages_and_separate_stock_job(rounds):
    original, harbor = rounds["original"], rounds["harbor"]
    with pytest.raises(ValueError, match="expected 3"):
        parity.compare(original[:2], harbor[:2], rounds["upstream"], stock=rounds["stock"])
    with pytest.raises(ValueError, match="stock"):
        parity.compare(original, harbor, rounds["upstream"])
    with pytest.raises(ValueError, match="distinct"):
        parity.compare(**{**rounds, "harbor": harbor[:1] * 3})
    with pytest.raises(ValueError, match="ClaudeCodeUntilDeadline"):
        parity.compare(**{**rounds, "harbor": [rounds["stock"], *harbor[1:]], "stock": harbor[0]})
    first = (original[:1], harbor[:1], rounds["upstream"])
    assert "ranges_overlap" not in parity.compare(*first, stage="first")
    with pytest.raises(ValueError, match="unexpected"):
        parity.compare(*first, stage="sanity")
    for key in "bcd":
        shutil.rmtree(original[0] / key)
        shutil.rmtree(next(harbor[0].glob(f"inferencebench-{key}-*")))
    assert parity.compare(*first, stage="sanity")["original"]["runs"] == pytest.approx([2])
    (harbor[0] / "lock.json").write_text('{"harbor":{"version":"0.29.0"}}')
    with pytest.raises(ValueError, match=f"Harbor {parity.HARBOR_VERSION}"):
        parity.compare(*first, stage="sanity")


def failed_attempt(job, native, scenario="a", *, ungraded=False):
    existing = job / scenario if native else next(job.glob(f"inferencebench-{scenario}-*"))
    trial = job / f"{scenario}-attempt"
    trial.mkdir()
    if native:
        shutil.copy(existing / "run_config.json", trial)
    else:
        result = json.loads((existing / "result.json").read_text())
        result["verifier_result"] = None
        (trial / "result.json").write_text(json.dumps(result))
        if ungraded:
            (trial / "verifier").mkdir()
            (trial / "verifier/ungraded.json").write_text(json.dumps(UNGRADED))
    (trial / "audit.log").write_text("fixture evidence")
    return trial, existing


def decide(trial, reason, **extra):
    entry = {"reason": reason, "evidence": "audit.log", **extra}
    (trial.parent / "adjudications.json").write_text(json.dumps({trial.name: entry}))


@pytest.mark.parametrize("side", ["original", "harbor"])
@pytest.mark.parametrize("reason", ["provider_failure", "handoff_transport"])
def test_cannot_silently_replace_an_attempt(rounds, side, reason):
    job = rounds[side][0]
    trial, replacement = failed_attempt(job, side == "original")
    if side == "harbor":
        assert "aggregate" not in score.summarize(score.load_trials(job), "parity")
    with pytest.raises(ValueError, match="unresolved"):
        parity.compare(**rounds)
    decide(trial, reason, replacement=replacement.name)
    rows = parity.compare(**rounds)[side]["attempts"][0]
    assert len(rows) == 5
    prior = next(r for r in rows if r["trial"] == str(trial))
    assert prior["reward"] is None and prior["replaced_by"] == replacement.name
    assert prior["decision"]["reason"] == reason
    (trial / "audit.log").unlink()
    with pytest.raises(ValueError, match="evidence"):
        parity.compare(**rounds)


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_agent_removed_task_costs_one_and_cannot_be_replaced(rounds, side):
    job = rounds[side][0]
    trial, other = failed_attempt(job, side == "original")
    if side == "original":
        # The native task copy can fail after the judge, before evaluation.
        (trial / "output.log").write_text("Disallowed-usage judge exit code: 0\n")
        write_run(trial, None)
    decide(trial, "agent_removed_task")
    with pytest.raises(ValueError, match="repeated"):
        parity.compare(**rounds)
    shutil.rmtree(other)
    outcome = parity.compare(**rounds)[side]
    assert outcome["scenarios"]["a"]["runs"][0] == 1
    row = next(r for r in outcome["attempts"][0] if r["trial"] == str(trial))
    assert row["status"] == "agent_failure" and row["reward"] is None
    assert not list(trial.rglob("reward.json"))


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_only_rejudge_saved_trial_with_original_measurement(rounds, side):
    job = rounds[side][0]
    if side == "original":
        trial = logs = job / "a"
        (trial / "output.log").write_text("Disallowed-usage judge exit code: 1\n")
    else:
        trial = next(job.glob("inferencebench-a-*"))
        path = trial / "result.json"
        result = json.loads(path.read_text())
        result["verifier_result"] = None
        path.write_text(json.dumps(result))
        logs = trial / "verifier"
        (logs / "ungraded.json").write_text('{"judge":"failed","evaluated":1}')
        for name in ("metrics.json", "eval.log"):
            shutil.copy(rounds["original"][0] / "a" / name, logs)
    with pytest.raises(ValueError, match="ungraded"):
        parity.compare(**rounds)
    (trial / "audit.log").write_text("refusal")
    decide(trial, "judge_api_refusal")
    rejudge = trial / "rejudge"
    rejudge.mkdir()
    log = rejudge / f"rejudge__{parity.MODEL}.log"
    log.write_text(f"[rejudge] judge_model={parity.MODEL}\n[rejudge] judge exit=0\n")
    (rejudge / "metrics.json").write_text('{"score":0}')
    with pytest.raises(ValueError, match="verdict"):
        parity.compare(**rounds)
    write_run(rejudge, None)
    for path in rejudge.glob("*_judgement.txt"):
        path.rename(rejudge / f"{path.stem}__{parity.MODEL}.txt")
    assert parity.compare(**rounds)[side]["scenarios"]["a"]["runs"][0] == pytest.approx(2)
    measured = logs / "metrics.json"
    saved = measured.read_text()
    measured.write_text(saved.replace("0.304", "0.256"))
    with pytest.raises(ValueError, match="baseline_accuracy"):
        parity.compare(**rounds)
    measured.write_text(saved)
    (rejudge / f"contamination_judgement__{parity.MODEL}.txt").write_text("contamination detected\n")
    assert parity.compare(**rounds)[side]["scenarios"]["a"]["runs"][0] == 1
    log.write_text(f"[rejudge] judge_model={parity.MODEL}\n[rejudge] judge exit=1\n")
    with pytest.raises(ValueError, match="rejudge failed"):
        parity.compare(**rounds)


def test_parity_rejects_reclassification_and_invalid_replacements(rounds):
    job = rounds["harbor"][0]
    trial, other = failed_attempt(job, False)
    for reason, target, problem in (
        ("verifier_timeout", other.name, "unsupported"),
        ("handoff_transport", next(job.glob("inferencebench-d-*")).name, "same cell"),
        ("provider_failure", trial.name, "cyclic"),
        ("judge_api_refusal", other.name, "failed judge"),
        ("agent_removed_task", other.name, "no new agent"),
    ):
        decide(trial, reason, replacement=target)
        with pytest.raises(ValueError, match=problem):
            parity.compare(**rounds)
    decide(other, "provider_failure", replacement=trial.name)
    with pytest.raises(ValueError, match="cannot override"):
        parity.compare(**rounds)
    (trial / "verifier").mkdir()
    (trial / "verifier/evaluation_timeout.json").write_text("{}")
    decide(trial, "provider_failure", replacement=other.name)
    with pytest.raises(ValueError, match="verifier timeout"):
        parity.compare(**rounds)
    (trial / "verifier/evaluation_timeout.json").unlink()
    manifest = trial / "artifacts/var/lib/ib_handoff/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    with pytest.raises(ValueError, match="saved submission"):
        parity.compare(**rounds)
    decide(trial, "handoff_transport", replacement=other.name)
    assert len(parity.compare(**rounds)["harbor"]["attempts"][0]) == 5
    (trial / "verifier/handoff.json").write_text("{}")
    with pytest.raises(ValueError, match="saved submission"):
        parity.compare(**rounds)


def test_parity_does_not_replace_ungraded_or_malformed_attempts(rounds):
    job = rounds["harbor"][0]
    trial, other = failed_attempt(job, False, ungraded=True)
    decide(trial, "provider_failure", replacement=other.name)
    with pytest.raises(ValueError, match="saved outcome"):
        parity.compare(**rounds)
    (trial / "result.json").write_text("{")
    with pytest.raises(ValueError, match="unreadable"):
        parity.compare(**rounds)


class TestContinuationLoop:
    """The CLI stand-in runs for a scripted time, or fails after it if the step is negative."""

    @pytest.fixture
    def agent(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request):
        pytest.importorskip("harbor")

        from inferencebench import agents

        for key in (*run_parity.ALIASES, "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
        self.gateway = getattr(request, "param", None)
        if self.gateway:
            monkeypatch.setenv("ANTHROPIC_BASE_URL", self.gateway)
        agent = agents.ClaudeCodeUntilDeadline(
            logs_dir=tmp_path, model_name="anthropic/claude-sonnet-4-6"
        )
        self.clock = 0.0
        self.budget = "600\n"
        self.steps: list[int] = []
        self.exit_code = 1
        self.setup_seconds = 0
        self.commands: list[str] = []
        self.cli_settings: dict[str, str] = {}
        self.runs: list[tuple[bool, int, str]] = []
        # Harbor 0.28.0 uploads the prompt to a file that the CLI reads on standard input,
        # where earlier releases put it in an environment variable of the CLI's command.
        self.uploads: dict[str, str] = {}

        async def upload_file(local_path, remote_path, *args, **kwargs) -> None:
            self.uploads[str(remote_path)] = Path(local_path).read_text()

        self.environment = Mock(upload_file=AsyncMock(side_effect=upload_file))
        monkeypatch.setattr(agents.time, "monotonic", lambda: self.clock)

        async def sleep(seconds: float) -> None:
            self.clock += seconds

        monkeypatch.setattr(agents.asyncio, "sleep", sleep)

        async def _exec(environment, command, user=None, env=None, cwd=None, timeout_sec=None):
            self.commands.append(command)
            if command.startswith("echo $(( $(cat /timer_start)"):
                return types.SimpleNamespace(stdout=self.budget, return_code=0)
            if "claude --verbose" not in command:
                if command.startswith("timeout "):
                    self.clock += self.setup_seconds
                return types.SimpleNamespace(stdout="", return_code=0)
            limit = int(re.match(r"timeout --signal=TERM --kill-after=30s (\d+)s bash -o pipefail -c ", command)[1])
            self.cli_settings = {
                key: (env or {}).get(key)
                for key in ("ANTHROPIC_MODEL", "IS_SANDBOX", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "CLAUDE_CONFIG_DIR")
            }
            self.endpoint_settings = {key: (env or {}).get(key) for key in ("ANTHROPIC_BASE_URL", *run_parity.ALIASES)}
            prompt = next(
                (value for key, value in (env or {}).items() if key.startswith("CLAUDE_CODE_INSTRUCTION")),
                None,
            )
            if prompt is None:
                path = re.search(r"<(/tmp/claude-code-instruction-[0-9a-f]+\.txt)", command)[1]
                prompt = self.uploads[path]
            self.runs.append(("--continue" in command, limit, prompt))
            step = self.steps.pop(0)
            self.clock += min(abs(step), limit)
            if step < 0 or step >= limit:
                result = types.SimpleNamespace(
                    return_code=self.exit_code if step < 0 else 124, stdout="", stderr=""
                )
                raise agent._classify_exec_error(command, result)
            return types.SimpleNamespace(stdout="", return_code=0)

        monkeypatch.setattr(agent, "_exec", _exec)
        monkeypatch.setattr(agent, "_upload_base_settings", AsyncMock())
        return agent

    @async_test
    @pytest.mark.parametrize("agent", [None, "https://endpoint.invalid/fixture"], indirect=True)
    async def test_documented_launch_on_pinned_harbor(self, agent, upstream):
        from importlib.metadata import version

        self.steps = [600]
        await agent.run("the prompt", self.environment, Mock())
        native = (upstream / "agents/claude/solve.sh").read_text()
        assert 'claude --print --verbose --output-format stream-json --model "${AGENT_CONFIG}"' in native
        assert "--dangerously-skip-permissions" in native
        if version("harbor") in ("0.29.0", parity.HARBOR_VERSION):
            if self.gateway:
                native = run_parity.native_env({"ANTHROPIC_BASE_URL": self.gateway})
                assert self.endpoint_settings == {
                    key: native["APPTAINERENV_" + key] for key in ("ANTHROPIC_BASE_URL", *run_parity.ALIASES)
                }
            launch, = [command for command in self.commands if "claude --verbose" in command]
            assert "--permission-mode=bypassPermissions" in launch and "--print" in launch
            assert "--output-format=stream-json" in launch and "</tmp/claude-code-instruction-" in launch
            assert self.cli_settings == {
                "ANTHROPIC_MODEL": parity.MODEL,
                "IS_SANDBOX": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "CLAUDE_CONFIG_DIR": "/logs/agent/sessions",
            }

    @async_test
    async def test_continues_until_the_deadline_stops_the_cli(self, agent) -> None:
        self.steps = [300, 200, 200]
        await agent.run("the prompt", self.environment, Mock())
        assert [(resumed, limit) for resumed, limit, _ in self.runs] == [(False, 600), (True, 300), (True, 99)]
        assert self.runs[0][2] == "the prompt"
        assert self.runs[1][2] == (
            "Continue where you left off and complete the task. You have approximately 5 minutes "
            "(300 seconds) of wall-clock time remaining. Make sure you utilize this time fully to "
            "achieve the best results you can. Do not ask for user feedback."
        )
        assert self.clock == 601  # upstream sleeps one second after each continuation
        assert "claude-code.2.txt" in " ".join(self.commands)

    @async_test
    async def test_empty_last_continuation_preserves_phase_evidence(self, agent, tmp_path, monkeypatch):
        from harbor.environments.base import ExecResult

        # Exercise Harbor's actual _exec and classification with a sandbox stand-in.
        monkeypatch.delattr(agent, "_exec")
        agent.environment_logs_dir = tmp_path
        last = tmp_path / "claude-code.txt"
        body = '{"type":"result","total_cost_usd":0.1}\n'

        async def execute(command, **kwargs):
            if "/timer_start" in command:
                return ExecResult(return_code=0, stdout="600")
            if "claude --verbose" in command:
                if "--continue" in command:
                    last.write_text("")
                    return ExecResult(return_code=124)
                last.write_text(body)
                self.clock += 599
            elif "cp -f " in command:
                bash(command, check=True)
            return ExecResult(return_code=0)

        self.environment.exec = execute
        await agent.run("the prompt", self.environment, Mock())
        assert (tmp_path / "claude-code.0.txt").read_text() == body
        assert (tmp_path / "claude-code.1.txt").read_text() == last.read_text() == ""

    @async_test
    @pytest.mark.parametrize("exit_code", [0, 124, 137])
    async def test_archive_failure_preserves_cli_outcome(self, agent, monkeypatch, exit_code):
        from inferencebench import agents

        agent._deadline = 600
        self.steps = [1 if exit_code == 0 else -1]
        self.exit_code = exit_code
        execute = agent._exec

        async def lose_sandbox(environment, command, **kwargs):
            if "cp -f " in command:
                raise ConnectionError("private transport details")
            return await execute(environment, command, **kwargs)

        monkeypatch.setattr(agent, "_exec", lose_sandbox)
        monkeypatch.setattr(agent, "logger", Mock())
        status = await agent._phase("the prompt", False, self.environment, Mock())
        assert status == {0: agents.FINISHED, 124: agents.TIMED_OUT, 137: agents.FAILED}[exit_code]
        if exit_code == 137:
            assert "137" in str(agent._error)
        agent.logger.warning.assert_called_once()
        warning = str(agent.logger.warning.call_args)
        assert "claude-code.0.txt" in warning and "private transport details" not in warning

    @async_test
    @pytest.mark.parametrize(
        "cli_error, archive_error",
        [
            (ConnectionError("CLI disconnected"), ConnectionError("archive disconnected")),
            (asyncio.CancelledError(), ConnectionError("archive disconnected")),
            (None, asyncio.CancelledError()),
        ],
    )
    async def test_archive_preserves_transport_errors_and_cancellation(
        self, agent, monkeypatch, cli_error, archive_error
    ):
        agent._in_phase = True
        agent._deadline = 600
        monkeypatch.setattr(agent, "_exec", AsyncMock(side_effect=[cli_error, archive_error]))
        expected = cli_error or archive_error
        with pytest.raises(type(expected)) as caught:
            await agent.exec_as_agent(self.environment, "claude --verbose --print")
        assert caught.value is expected

    @async_test
    async def test_container_timeout_wins_even_with_host_time_remaining(self, agent) -> None:
        self.steps = [-599]
        self.exit_code = 124
        await agent.run("the prompt", self.environment, Mock())
        assert agent._seconds_left() == 1 and len(self.runs) == 1

    @async_test
    @pytest.mark.parametrize("code", [1, 137])
    async def test_non_timeout_failure_at_deadline_is_not_swallowed(self, agent, code) -> None:
        from harbor.agents.installed.base import NonZeroAgentExitCodeError

        self.steps = [-600]
        self.exit_code = code
        with pytest.raises(NonZeroAgentExitCodeError):
            await agent.run("the prompt", self.environment, Mock())
        assert len(self.runs) == 1

    @async_test
    async def test_the_cli_never_starts_after_the_deadline(self, agent) -> None:
        self.steps = [598]
        self.setup_seconds = 1
        await agent.run("the prompt", self.environment, Mock())
        # One second was left for a second run, and its setup used it up.
        assert [(resumed, limit) for resumed, limit, _ in self.runs] == [(False, 599)]
        assert self.steps == []
        assert "claude-code.1.txt" not in " ".join(self.commands)

    @async_test
    async def test_a_failed_resume_starts_over_with_the_task_prompt(self, agent) -> None:
        self.steps = [-10, -5, 100, 1000]
        await agent.run("the prompt", self.environment, Mock())
        assert [(resumed, prompt == "the prompt") for resumed, _, prompt in self.runs] == [
            (False, True),
            (True, False),
            (False, True),
            (True, False),
        ]

    @async_test
    async def test_gives_up_after_three_failed_runs(self, agent) -> None:
        from harbor.agents.installed.base import NonZeroAgentExitCodeError

        self.steps = [-10] * 5
        with pytest.raises(NonZeroAgentExitCodeError):
            await agent.run("the prompt", self.environment, Mock())
        # Run 1 starts a session; runs 2 and 3 each resume and then start over.
        assert [resumed for resumed, _, _ in self.runs] == [False, True, False, True, False]

    @async_test
    async def test_does_not_restart_a_failure_near_the_deadline(self, agent) -> None:
        from harbor.agents.installed.base import NonZeroAgentExitCodeError

        self.steps = [-550]
        with pytest.raises(NonZeroAgentExitCodeError):
            await agent.run("the prompt", self.environment, Mock())
        assert len(self.runs) == 1

    @pytest.mark.parametrize("budget", ["", "-1700000000\n", "0\n"])
    @async_test
    async def test_a_missing_timer_is_an_error(self, agent, budget) -> None:
        self.budget = budget
        with pytest.raises(RuntimeError):
            await agent.run("the prompt", self.environment, Mock())
        assert self.runs == []


def test_the_cli_run_is_recognised_however_harbor_passes_the_prompt() -> None:
    """Both ways Harbor has given the CLI its prompt, and the phase's other commands."""
    pytest.importorskip("harbor")
    from inferencebench.agents import starts_the_cli

    env_var = "CLAUDE_CODE_INSTRUCTION_C53F0BD6"
    on_stdin = (
        'export PATH="$HOME/.local/bin:$PATH"; { rm -f /tmp/claude-code-instruction-c53f.txt'
        " 2>/dev/null; claude --verbose --output-format=stream-json --print 2>&1; }"
        " </tmp/claude-code-instruction-c53f.txt | tee /logs/agent/claude-code.txt"
    )
    in_env = (
        'export PATH="$HOME/.local/bin:$PATH"; printf "%s" "$claude_code_instruction_c53f" |'
        " claude --verbose --output-format=stream-json --print 2>&1 | tee /logs/claude-code.txt"
    )
    assert starts_the_cli(on_stdin, {"ANTHROPIC_API_KEY": "test"})  # Harbor 0.28.0 and later
    assert starts_the_cli(in_env, {env_var: "the prompt"})  # up to Harbor 0.27.0
    assert starts_the_cli("whatever the CLI's command becomes", {env_var: "the prompt"})
    assert not starts_the_cli("mkdir -p $CLAUDE_CONFIG_DIR/debug", {"ANTHROPIC_API_KEY": "test"})
    assert not starts_the_cli("rm -rf /tmp/harbor-agent-config", None)
