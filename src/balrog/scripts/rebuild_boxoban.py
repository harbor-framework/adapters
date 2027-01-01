"""Offline fixture builder. Run inside the pinned MiniHack game image."""
from collections import deque
import hashlib
import json
from pathlib import Path
import random
import sys

from game_server import Episode
from minihack.envs.boxohack import LEVELS_PATH, load_boxoban_levels


def solve(level):
    """Shortest unit-move BFS. Discard pushes into non-target wall corners."""
    cells = {complex(x, y): c for y, line in enumerate(level.splitlines())
             for x, c in enumerate(line) if c != "#"}
    start, = (p for p in cells if cells[p] == "@")
    goals = {p for p in cells if cells[p] == "."}
    boxes = frozenset(p for p in cells if cells[p] == "$")
    directions = {"north": -1j, "south": 1j, "east": 1, "west": -1}
    dead = {p for p in cells.keys() - goals if (p+1 not in cells or p-1 not in cells)
            and (p+1j not in cells or p-1j not in cells)}
    queue = deque([(start, boxes)])
    parents = {(start, boxes): None}
    while queue:
        state = pos, boxes = queue.popleft()
        if boxes == goals:
            actions = []
            while parents[state]:
                state, action = parents[state]
                actions.append(action)
            return actions[::-1]
        for action, delta in directions.items():
            target = pos + delta
            if target not in cells:
                continue
            new = boxes
            if target in boxes:
                dest = target + delta
                if dest not in cells or dest in boxes or dest in dead:
                    continue
                new = boxes.difference([target]).union([dest])
            child = target, new
            if child not in parents:
                parents[child] = state, action
                queue.append(child)
    raise ValueError("No solution")


def rebuild(manifest):
    for mode in ("hard", "medium/train"):
        folder = Path(LEVELS_PATH) / mode
        levels = load_boxoban_levels(folder)
        counts = [(path.name, path.read_text().splitlines().count("")) for path in sorted(folder.glob("*.txt"))]
        if sum(n for _, n in counts) != len(levels):
            raise ValueError("Level counts differ from MiniHack")
        for case in manifest["cases"]:
            ep = case["episode"]
            if "boxoban-" + mode.split("/")[0] not in ep["task_id"]:
                continue
            index = random.Random(ep["seed"]).randrange(len(levels))
            level = levels[index]
            ordinal = index
            for name, count in counts:
                if ordinal < count:
                    break
                ordinal -= count
            case["map"] = {"file": mode + "/" + name, "level": ordinal, "index": index,
                           "sha256": hashlib.sha256(level.encode()).hexdigest()}
            actions = solve(level)
            ep.pop("expected_initial_observation_sha256", None)
            game = Episode(ep, Path("/opt/balrog/balrog/config/config.yaml"))
            try:
                for step, action in enumerate(actions):
                    game.action(action, step)
                result = game.result()
            finally:
                game.env.close()
            if not (game.max_steps == 100 and len(actions) <= 100 and result["terminated"]
                    and result["progression"] == 1 and result["replay_verified"]):
                raise ValueError(ep["task_id"])
            ep["expected_initial_observation_sha256"] = game.initial_hash
            case["oracle"] = {"actions": actions, "expected_initial_observation_sha256": game.initial_hash,
                              "expected_transitions": [
                                  {k: t[k] for k in ("observation_sha256", "executed_action", "reward",
                                                     "terminated", "truncated")} for t in game.transitions],
                              "expected_progression": 1.0}
            case["oracle_status"] = "verified in the sorted MiniHack runtime with fresh native replay"
            case.pop("native_probe", None)
            case.pop("reference", None)
            print(ep["task_id"], name, ordinal, len(actions), flush=True)
    manifest["runtime"]["image"] = "MiniHack game Dockerfile with sorted Boxoban loader"
    if "source_report_sha256" in manifest:
        manifest["original_source_report_sha256"] = manifest.pop("source_report_sha256")
    manifest["boxoban_order"] = "Sort .txt filenames lexicographically before concatenating levels"
    return manifest


if __name__ == "__main__":
    data = rebuild(json.loads(Path(sys.argv[1]).read_text()))
    Path(sys.argv[2]).write_text(json.dumps(data, indent=2) + "\n")
