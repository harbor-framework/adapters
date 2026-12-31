# Where the original code first goes wrong

This describes the original code only. Nothing has been changed yet.

## The rule

`RDATE;TZID=PROBE_FIXED;VALUE=DATE-TIME:20240115T093000` must give exactly one date:
`2024-01-15T09:30:00+05:30`. `TZID` names the timezone, and the `tzids` mapping says what that
name means.

## What I actually ran on the original code

| Step | Observed value |
|---|---|
| Text before the first `:` | `'RDATE;TZID=PROBE_FIXED;VALUE=DATE-TIME'` |
| Text after it | `'20240115T093000'` |
| Split at `;` | `['RDATE', 'TZID=PROBE_FIXED', 'VALUE=DATE-TIME']` |
| Result of the call | `ValueError: unsupported RDATE parm: TZID=PROBE_FIXED` |

The public check `case-v1` agrees. Its control step passed (a plain RDATE works), and then it
reported this same error.

## The first deviation

It is in `_parse_rfc` in `src/dateutil/rrule.py`, in the branch for `RDATE`:

```python
elif name == "RDATE":
    for parm in parms:
        if parm != "VALUE=DATE-TIME":
            raise ValueError("unsupported RDATE parm: "+parm)
```

The first parameter is `TZID=PROBE_FIXED`. It is not `VALUE=DATE-TIME`, so the code raises the
error. The date text is never parsed, and the mapping is never used.

## The related path that already knows TZID

In the same function, `EXDATE` and `DTSTART` call `_parse_date_value`, which looks up `TZID`. Only
`RDATE` has its own, stricter loop. So the argument `tzids` exists, but `RDATE` cannot reach it.

## A second problem that waits behind the first

At the top of `_parse_rfc`, the pattern `TZID=(?P<name>[^:]+):` collects the timezone names. For this
line it finds `'PROBE_FIXED;VALUE=DATE-TIME'`, because it reads up to the `:` and does not stop at
the `;`. I ran the pattern and saw this value.

**Prediction, not something I ran:** if `RDATE` used `_parse_date_value` as it is, the lookup of
`PROBE_FIXED` would fail, the timezone would be skipped, and the date would have no timezone.
