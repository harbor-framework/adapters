# Where the original code first goes wrong

This describes the original code only. Nothing has been changed yet.

## The rule

An `Snmp` with six new counters set to 11 to 16 must list each name once in `Header()`, show the same
values in `ToSlice()`, and keep them in a `Copy()` even when the original changes later.

## What I actually ran on the original code

| Step | Observed value |
|---|---|
| Fields of `Snmp` | 30 |
| Entries in `Header()` and in `ToSlice()` | 30 and 30 |
| Field `MuxStreamsOpened` exists | no |
| `MuxStreamsOpened` in `Header()` | not found |
| Field `MuxBytesReceived` exists, or is in `Header()` | no, not found |

The public check `case-v1` agrees. Its control step passed, and then it reported `MISSING_API` for all
six names, with exit code 3.

## The first deviation

It is the first step of the example: setting `MuxStreamsOpened` to 11. The type `Snmp` in `snmp.go`
ends with `OOBPackets`. There is no field to hold the value, so a normal Go program that sets it does
not compile. `Header`, `ToSlice` and `Copy` never get a chance to be right or wrong about it.

## The related old path

I followed an existing counter, `OOBPackets`, to see how the pieces belong together:

- `Header()` returns a fixed list of names. `OOBPackets` is at position 29, the last one.
- `ToSlice()` returns a fixed list of values. Position 29 showed `7`, the value I had set.
- `Copy()` reads every field one by one into a new `Snmp`. After I changed the original to 8, the copy
  still had 7.
- `Reset()` sets every field to 0, one by one.

Nothing is automatic. A new counter needs one line in the type and one in each of the four methods.

## Prediction, not something I ran

If someone added only the six fields, the program would compile, but `Header()` and `ToSlice()` would
still have 30 entries, and `Copy()` would have 0 in the new fields.
