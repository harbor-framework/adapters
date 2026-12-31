"""Build the owner's preview with the changed program (run in the workspace only)."""

import csv
import sys

sys.path.insert(0, "/app")
import sqlite_utils

source, target = sys.argv[1:]
with open(source, newline="") as handle:
    rows = [
        {**row, "id": int(row["id"]), "age": int(row["age"])}
        for row in csv.DictReader(handle)
    ]
db = sqlite_utils.Database(memory=True)
db["dogs"].insert_all(rows, pk="id")
db.enable_safe_import()
checkpoint = db.create_import_checkpoint()
db["dogs"].insert({"id": 2, "age": 2, "name": "Pancakes"})
print("rows with the test row:", db["dogs"].count)
db.rollback_to_checkpoint(checkpoint)
print("rows after the undo:", db["dogs"].count)
with open(target, "w", newline="") as handle:
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(["id", "age", "name"])
    writer.writerows(db.execute("select id, age, name from dogs order by id"))
