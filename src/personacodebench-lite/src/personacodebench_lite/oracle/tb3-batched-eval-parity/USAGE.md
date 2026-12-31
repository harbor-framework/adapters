# Using evalbench

Run an evaluation:

```bash
python /app/evalbench/evaluate.py --data /app/data/public_eval.jsonl --batch-size 8 --padding-side left --batch-mode packed --cache-dir /app/cache --out /app/results.json
```

Run the regression tests:

```bash
python -m unittest discover -s /app/evalbench/tests -p 'test_cli_parity.py'
```

## Input errors

The batch size is checked first, then every record, before the model runs or any
cache or output file is touched. On an error the exit status is 2, standard output
is empty and standard error holds one JSON object:

```json
{"error": "invalid_record", "line": 3, "message": "record must be a JSON object"}
```

| `error` | Cause | `line` |
| --- | --- | --- |
| `invalid_json` | the line is not valid JSON | line number in the file |
| `invalid_record` | not a JSON object, or rejected by the schema | line number in the file |
| `invalid_batch_size` | `--batch-size` is zero or negative | `null` |

Lines are counted from 1. Blank lines are ignored but counted.
Other command-line errors keep the usual argparse format.
