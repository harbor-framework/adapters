# How the patch fixes the example, and what happens at the boundary

## The mechanism

Two places in `src/dateutil/rrule.py` work together:

1. **`RDATE` now uses the shared path.** The strict loop is gone. The branch calls
   `_parse_date_value`, as `EXDATE` and `DTSTART` already did.
2. **The timezone name is read correctly.** The pattern is now `TZID=(?P<name>[^:;]+)[:;]`. It stops
   at `;` as well as at `:`.

For `RDATE;TZID=PROBE_FIXED;VALUE=DATE-TIME:20240115T093000`:
1. The pattern finds `PROBE_FIXED`.
2. `_parse_date_value` sees `TZID=PROBE_FIXED` and gets the timezone from the mapping.
3. `VALUE=DATE-TIME` is an allowed parameter, so the loop goes on.
4. The text is parsed to 09:30 without a timezone. `date.tzinfo is None` is true, so
   `date.replace(tzinfo=TZID)` adds +05:30 and leaves the clock time as it is.

`case-v1` passes on the current code, with the value `2024-01-15T09:30:00+05:30`.

Both changes are needed. With only the first one, the name would still be read as
`PROBE_FIXED;VALUE=DATE-TIME`, and the lookup would skip it.

## The boundary: the same text with a `Z` at the end

`Z` means UTC, but `TZID` says +05:30. Both cannot be true.

1. Steps 1 to 3 are the same, so the timezone from `TZID` is known.
2. `20240115T093000Z` is parsed to a date that already has the timezone UTC.
3. `date.tzinfo is None` is now false. The `else` branch raises
   `ValueError('date property specifies multiple timezones')`.

I ran `case-v1-boundary` on the current code, and it passed with exactly this message.

## What already worked, and what is new

- **Already worked:** a plain `RDATE`, and `RDATE;VALUE=DATE-TIME`. The check for two timezones
  existed too, but only `EXDATE` and `DTSTART` reached it, and its message was
  `DTSTART/EXDATE specifies multiple timezone`.
- **New:** `RDATE` accepts `TZID` and `VALUE=DATE`, reaches that check, and the message is the same
  for all three.
- **On the original code** the boundary example also failed with an error, but with the wrong one:
  `unsupported RDATE parm: TZID=PROBE_FIXED`.

A date without `TZID` still skips this whole branch, so it comes out as before.

## Why this is not hardcoded

The pattern accepts any name up to `:` or `;`, and the timezone comes from whatever `tzids` the
caller passes. No example name appears in the source.

## Limits

- A name that is not in the mapping is not reported. The lookup returns nothing, and the date stays
  without a timezone. I read this in the code; I did not run it.
- The patch also adds text output, comparison, set operations and calendar files. These two examples
  do not check any of that.
- The existing public tests passed. They and these examples are not a proof for every input.
