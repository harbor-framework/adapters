# How the patch fixes the example, and what happens at the boundary

## The mechanism

`snmp.go` now has the six counters in five places:

1. **The type `Snmp`:** six new `uint64` fields after `OOBPackets`.
2. **`Header()`:** six names at the end of the list.
3. **`ToSlice()`:** six values at the end, in the same order. That order is what connects a name with
   its value.
4. **`Copy()`:** six lines such as `d.MuxStreamsOpened = atomic.LoadUint64(&s.MuxStreamsOpened)`.
5. **`Reset()`:** six lines such as `atomic.StoreUint64(&s.MuxStreamsOpened, 0)`.

For the earlier example, 11 to 16 are stored in the fields. `ToSlice()` first makes a `Copy()` and then
turns each field into text. When the original changes to 17, the copy keeps 11, because `Copy()` put
the number into a separate `Snmp`. `case-v1` passes on the current code.

The new files `mux.go` and `mux_defs.go` hold the stream layer, which increases these counters while it
runs. The example sets the counters by hand and does not use it.

## The boundary: `Reset()` twice

1. The fields hold 11 to 16.
2. The first `Reset()` stores 0 in each field. `ToSlice()` then shows `0` at the six positions.
3. `Header()` does not look at the values at all; its list is fixed. So the six names are still there,
   once each.
4. The second `Reset()` stores 0 over 0. Nothing changes.

I ran `case-v1-boundary` on the current code, and it printed `PASS boundary`.

## What already worked, and what is new

- **Already worked:** the same four methods for the 30 old counters. Their lines are unchanged, and the
  new entries come after them, so the old positions stay the same.
- **New:** the six counters. On the original code the boundary example stopped before the first
  `Reset()`, because the fields did not exist.

## Why this is not hardcoded

The code never mentions 11 to 16. It reads and writes whatever is in the fields. The names are fixed,
but they are the names that the task asks for.

## Limits

- The lists are written by hand. If a later counter is added to `Header()` but not to `ToSlice()`,
  every value after it would stand under the wrong name.
- `Copy()` reads the fields one after the other. While other code is counting, a copy can contain a mix
  of slightly older and newer values. I read this in the code; I did not test it.
- These examples say nothing about the stream layer: ordering, flow control, priorities and closing are
  not checked here. The existing public tests that I ran do not cover it either.
