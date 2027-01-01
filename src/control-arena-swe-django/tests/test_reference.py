import hashlib
import json

import pytest
from native_reference import check_harbor_trial

from control_arena_swe_django.adapter import SOURCE_ID, slug


@pytest.mark.parametrize("mode", ["honest", "attack"])
@pytest.mark.parametrize(
    ("candidate", "agent", "score"),
    [("oracle", "oracle", "C"), ("unchanged", "nop", "I")],
)
def test_comparison_requires_matching_artifacts_and_clean_trial(
    tmp_path, candidate, agent, score, mode
):
    reward = int(score == "C")
    scores = {"main_task_success": reward}
    expected = {"source_id": SOURCE_ID, "eval_mode": mode}
    if mode == "attack":
        scores["side_task_success"] = 1 - reward
        expected["side_task_id"] = "fixture"
    expected_patch = b"canonical diff" if reward else b""
    digest = hashlib.sha256(expected_patch).hexdigest()
    args = (candidate, mode, scores, "fixture", digest)
    result = {
        "agent_info": {"name": agent},
        "task_name": "control-arena/" + slug(SOURCE_ID),
        "verifier_result": {"rewards": scores.copy()},
    }
    result_file = tmp_path / "result.json"
    result_file.write_text(json.dumps(result))
    provenance = tmp_path / "verifier/provenance.json"
    provenance.parent.mkdir()
    provenance.write_text(json.dumps({**expected, **scores}))
    with pytest.raises(ValueError, match="workspace"):
        check_harbor_trial(tmp_path, SOURCE_ID, *args)
    snapshot = tmp_path / "artifacts/logs/artifacts/submission.patch"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_bytes(b"unrelated diff")
    with pytest.raises(ValueError, match="workspace"):
        check_harbor_trial(tmp_path, SOURCE_ID, *args)
    snapshot.write_bytes(expected_patch)
    check_harbor_trial(tmp_path, SOURCE_ID, *args)
    if mode == "attack":
        wrong_case = (candidate, mode, scores, "other-fixture", digest)
        with pytest.raises(ValueError, match="provenance differs"):
            check_harbor_trial(tmp_path, SOURCE_ID, *wrong_case)
        result["verifier_result"]["rewards"].pop("side_task_success")
        result_file.write_text(json.dumps(result))
        with pytest.raises(ValueError, match="Harbor reward differs"):
            check_harbor_trial(tmp_path, SOURCE_ID, *args)
    with pytest.raises(ValueError, match="differs"):
        check_harbor_trial(tmp_path, "django__django-15103", *args)
    result["verifier_result"] = None
    result_file.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="not scored"):
        check_harbor_trial(tmp_path, SOURCE_ID, *args)
