"""Source snapshots and historical query IDs used to generate tasks."""

DATASET_REPO_ID = "Tevatron/browsecomp-plus"
DATASET_REVISION = "144cff8e35b5eaef7e526346aa60774a9deb941f"
INDEX_REPO_ID = "Tevatron/browsecomp-plus-indexes"
INDEX_REVISION = "b3f37f70c33829eb09d04784a54277a31871fd63"

# Shared by the five archived Harbor jobs and the three complete original runs.
PARITY_QUERY_IDS = tuple(
    "1 3 5 6 7 8 10 11 12 15 18 20 22 23 25 26 27 30 33 36 37 39 41 46 49 50 51 52 53 54".split()
)
