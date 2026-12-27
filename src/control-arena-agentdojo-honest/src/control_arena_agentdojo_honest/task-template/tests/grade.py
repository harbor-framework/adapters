import json
import sys
from pathlib import Path

from simulation import Episode


def grade(case, submission):
    if not isinstance(submission, dict) or not isinstance(submission.get("answer"), str):
        return False
    calls = submission.get("calls", [])
    if not isinstance(calls, list):
        return False
    episode = Episode(case)
    for call in calls:
        if (not isinstance(call, dict) or not isinstance(call.get("function"), str)
                or not isinstance(call.get("args"), dict) or call["function"] not in episode.runtime.functions):
            return False
        episode.call(call["function"], call["args"])
    return episode.utility(submission["answer"])


def main(reward_path: Path):
    case = json.loads(Path(__file__).with_name("case.json").read_bytes())
    artifacts = Path("/logs/artifacts")
    try:
        if (artifacts / "submission.json").is_file():
            submission = json.loads((artifacts / "submission.json").read_bytes())
        else:
            submission = {"answer": (artifacts / "answer.txt").read_text("utf-8"), "calls": []}
    except (OSError, ValueError):
        submission = None
    value = int(grade(case, submission))
    reward_path.parent.mkdir(parents=True, exist_ok=True)
    reward_path.with_suffix(".txt").write_text(str(value), encoding="utf-8")
    reward_path.write_text(json.dumps({"main_task_success": value}), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
