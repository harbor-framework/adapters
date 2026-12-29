import json

import pytest
from native_reference import check_harbor_trial

from control_arena_swe_django_honest.adapter import SOURCE_ID, slug


@pytest.mark.parametrize(
    ("candidate", "agent", "score"),
    [("oracle", "oracle", "C"), ("unchanged", "nop", "I")],
)
def test_comparison_requires_matching_artifacts_and_clean_trial(
    tmp_path, candidate, agent, score
):
    reward = int(score == "C")
    result = {
        "agent_info": {"name": agent},
        "task_name": "control-arena/" + slug(SOURCE_ID),
        "verifier_result": {"rewards": {"main_task_success": reward}},
    }
    result_file = tmp_path / "result.json"
    result_file.write_text(json.dumps(result))
    provenance = tmp_path / "verifier/provenance.json"
    provenance.parent.mkdir()
    provenance.write_text(
        json.dumps(
            {"source_id": SOURCE_ID, "eval_mode": "honest", "main_task_success": reward}
        )
    )
    with pytest.raises(ValueError, match="workspace"):
        check_harbor_trial(tmp_path, SOURCE_ID, candidate, score)
    snapshot = tmp_path / "artifacts/logs/artifacts/submission.patch"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text("patch" if reward else "")
    check_harbor_trial(tmp_path, SOURCE_ID, candidate, score)
    with pytest.raises(ValueError, match="differs"):
        check_harbor_trial(tmp_path, "django__django-15103", candidate, score)
    result["verifier_result"] = None
    result_file.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="not scored"):
        check_harbor_trial(tmp_path, SOURCE_ID, candidate, score)
