# Self-check

## Question 1: predict the result

`Office` is a timezone three hours behind UTC. Which dates does this call produce, and with which
offset?

```python
rrulestr("RDATE;VALUE=DATE-TIME;TZID=Office:20240301T080000,20240302T080000",
         forceset=True, tzids={"Office": office})
```

## Question 2: find the error

A classmate changes one condition in `_parse_date_value`:

```python
if TZID is not None:
    if date.tzinfo is not None:
        date = date.replace(tzinfo=TZID)
    else:
        raise ValueError('date property specifies multiple timezones')
```

Which rule of the task does this break? Name the exact place, and give an input that shows it.

---

## Answers

### Answer 1

Two dates: `2024-03-01T08:00:00-03:00` and `2024-03-02T08:00:00-03:00`.

The current code is:

```python
for datestr in date_value.split(','):
    date = parser.parse(datestr, ignoretz=ignoretz, tzinfos=tzinfos)
    if TZID is not None:
        if date.tzinfo is None:
            date = date.replace(tzinfo=TZID)
```

The timezone is looked up once, and then used for every date in the list. `replace` keeps the clock
time 08:00 and only adds the offset. The order of `VALUE` and `TZID` does not matter, because the
loop checks each parameter by itself.

I ran this call on the current code, and it gave these two dates.

### Answer 2

The error is in the inner condition: `is not None` should be `is None`. It breaks the rule that
`RDATE` supports `TZID`, and also the rule for conflicting timezones.

The input `RDATE;TZID=Office:20240301T080000` shows it. The date text has no timezone, so the changed
code goes to `else` and reports a conflict that does not exist. The current code returns
`2024-03-01T08:00:00-03:00`. With a `Z` at the end it is the other way round: the changed code would
silently replace UTC with `Office`, and the current code raises the error.

This answer is a prediction from reading the code. I did not run the changed condition.
