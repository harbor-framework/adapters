from importlib.util import find_spec

# These suites import opt-in parity dependencies during collection.
collect_ignore = []
if find_spec("openai") is None:
    collect_ignore.extend(
        ["test_parity_judge.py", "test_parity_cross_grade_summarize.py"]
    )
if find_spec("stirrup") is None:
    collect_ignore.extend(
        ["test_parity_docker_backend.py", "test_parity_original_run.py"]
    )
if find_spec("harbor") is None or find_spec("stirrup") is None:
    collect_ignore.append("test_stirrup_runner.py")
