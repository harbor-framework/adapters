# SA-CCR recalculation

```bash
python /app/recalculate_saccr.py
```

This reads `/app/inputs/` and writes two files to `/app/output/`:

- `sa_ccr_results.csv`: one row per netting set.
- `sa_ccr_workings.xlsx`: the workings, one sheet per netting set.

The reporting date is always 2025-04-29.

| Option | Default | Purpose |
| --- | --- | --- |
| `--input-dir ABSOLUTE_DIRECTORY` | `/app/inputs` | read a copied input tree |
| `--output-dir ABSOLUTE_DIRECTORY` | `/app/output` | write the two files elsewhere; created if missing |

Neither option changes the date or the method. Input files are never changed.

It needs only Python 3.11 and its standard library, and no network access.

## Validation

All inputs are checked before either output is replaced. These files must exist:
`portfolio.csv`, `counterparties.csv`, `csa_terms.csv`, `dispute_log.csv`,
`fx_spot.csv`, `supervisory_factors.csv`, `supervisory_vols.csv` and
`risk_weights.csv`. `implied_vols.csv` and the holiday calendars are not used.

On a validation error the exit status is 2, standard output is empty, existing
outputs are unchanged and standard error holds one JSON object:

| Field | Content |
| --- | --- |
| `status` | `error` |
| `code` | `missing_input`, `invalid_input` or `missing_lookup` |
| `source` | absolute path of the input file |
| `message` | the missing file, the bad row and column, or the missing key |

## Success

The exit status is 0 and standard output holds one JSON object with `status`
(`ok`), `as_of` (`2025-04-29`), `input_dir`, `output_dir` and `netting_sets`.
Each netting set has `counterparty_id`, `trade_count`, `ead_usd`, `rwa_usd` and
`capital_requirement_usd`. The amounts equal the CSV. The supplied inputs give
eight trades for CP_A and five for CP_B.
