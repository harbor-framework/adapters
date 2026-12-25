"""Every task-specific decision of the adapter, in one reviewable place."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SolutionDriver:
    """A reference that has to act on a service instead of only writing files."""

    module: str
    # Files copied from the upstream task package to ``solution/data``.
    data: tuple[str, ...] = ()


@dataclass(frozen=True)
class TaskOverride:
    extra_packages: tuple[str, ...] = ()
    preserve_file_identity: bool = False
    defer_prepare_until_access: bool = False
    # Trusted evidence that only the controller may publish.
    reserved_paths: tuple[str, ...] = ()
    solution: SolutionDriver | None = None
    # Third-party credit that has to stay with the task.
    attribution: str = ""
    # Values the upstream reference setup expects, read from the seeded files.
    state_files: dict[str, str] = field(default_factory=dict)


_LEGACY = "tests/ground_truth/legacy"

OVERRIDES: dict[str, TaskOverride] = {
    "052-local-html-dom-form-extract": TaskOverride(
        reserved_paths=(".hb_trusted_appointment_state.json",),
        solution=SolutionDriver(
            "appointment", ("tests/ground_truth/expected_appointment.json",)
        ),
    ),
    "066-async-ops-window-rollup": TaskOverride(
        # Files must appear while the agent works, not while it is installed.
        defer_prepare_until_access=True,
        solution=SolutionDriver("async_updates"),
    ),
    "094-alert-routing-repair": TaskOverride(
        reserved_paths=(".hb_trusted_alertmanager_state.json",),
        solution=SolutionDriver(
            "alertmanager", ("tests/ground_truth/reference_apply.py",)
        ),
    ),
    "135-log-rotation-checkpoint-recovery": TaskOverride(
        # The grader compares the checkpoint with the live inode of the log.
        preserve_file_identity=True,
        state_files={"baseline_checkpoint": "repo/state/checkpoint.json"},
    ),
    "269-constrained-shopping-cart-update": TaskOverride(
        attribution="Task structure adapted from the Mind2Web dataset, "
        "Deng et al., CC BY 4.0. All content was rewritten upstream.",
        solution=SolutionDriver(
            "shopping_cart",
            (
                f"{_LEGACY}/oracle/solve.py",
                f"{_LEGACY}/fixtures/task_constraints.json",
            ),
        ),
    ),
    "270-idempotent-family-hotel-booking": TaskOverride(
        attribution="Task type adapted from API-Bank, Apache-2.0. "
        "All content was rewritten upstream.",
        solution=SolutionDriver("hotel_booking", (f"{_LEGACY}/oracle/solve.py",)),
    ),
    "271-itemized-shared-expense-requests": TaskOverride(
        solution=SolutionDriver("shared_expense", (f"{_LEGACY}/oracle/solve.py",)),
    ),
    "272-video-compression-fidelity-delivery": TaskOverride(
        # The upstream task README requires ffmpeg and ffprobe in both images and
        # says that its generic images do not install them yet.
        extra_packages=("ffmpeg",),
    ),
    "274-collaboration-materials-reminder-close": TaskOverride(
        solution=SolutionDriver(
            "collaboration_materials", (f"{_LEGACY}/oracle/reference_state.json",)
        ),
    ),
}


@dataclass(frozen=True)
class Exclusion:
    kind: str
    reason: str


_NESTED_DOCKER = Exclusion(
    "nested-docker",
    "The upstream hook grades submitted code in sibling containers created "
    "through the host Docker socket. Harbor verifiers do not provide one, and "
    "mounting it would hand control of the host to the container that runs "
    "submitted code.",
)


def _license_review(source: str, terms: str) -> Exclusion:
    return Exclusion(
        "license-review",
        f"{source} {terms} The upstream README applies Apache-2.0 'unless otherwise "
        "noted', so the authors have to confirm that the task may be redistributed.",
    )


_NOTES = "tests/ground_truth/legacy/fixtures/LICENSES.md"

# Tasks 263, 264 and 265 have both problems: their LICENSES.md files also limit
# use to the original project.
EXCLUSIONS: dict[str, Exclusion] = {
    "256-incident-evidence-postmortem": _license_review(
        _NOTES, "forbids external redistribution without separate approval."
    ),
    "257-equipment-inspection-word-form": _license_review(
        _NOTES, "limits the assets and code to use inside the project."
    ),
    "261-sales-analysis-formula-workbook": _license_review(
        _NOTES, "grants no external redistribution for the tests and references."
    ),
    "262-user-service-registration-repair": _NESTED_DOCKER,
    "263-stateful-python-rpc-service": _NESTED_DOCKER,
    "264-node-record-processing-contract": _NESTED_DOCKER,
    "265-weekly-operations-brief-generator": _NESTED_DOCKER,
    "267-eldercare-research-evidence-report": _license_review(
        "workspace/input/LICENSE.txt",
        "permits redistribution of the fixtures only 'within the project'.",
    ),
    "272-video-compression-fidelity-delivery": _license_review(
        _NOTES, "limits the case to internal use until it is reviewed again."
    ),
    "273-safe-skill-archive-packaging": _license_review(
        "SOURCE_MANIFEST.json", "marks the files as internal project material."
    ),
}
