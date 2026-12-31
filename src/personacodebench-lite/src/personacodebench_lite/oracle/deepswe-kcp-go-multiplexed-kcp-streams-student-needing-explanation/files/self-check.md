# Self-check

## Question 1: predict the result

What are the `MuxFramesSent` entries in `a.ToSlice()` and `b.ToSlice()` at the end?

```go
a := &Snmp{MuxFramesSent: 4}
b := a.Copy()
a.Reset()
b.MuxFramesSent += 2
```

## Question 2: find the error

A classmate changes one line in `Copy()` in `snmp.go`:

```go
d.MuxFramesSent = atomic.LoadUint64(&s.MuxFramesSent)
d.MuxFramesReceived = atomic.LoadUint64(&s.MuxFramesSent)
```

Which behavior does this break? Name the exact place, and give an input that shows it.

---

## Answers

### Answer 1

`"0"` for `a` and `"6"` for `b`.

The current code is:

```go
d.MuxFramesSent = atomic.LoadUint64(&s.MuxFramesSent)   // in Copy
atomic.StoreUint64(&s.MuxFramesSent, 0)                 // in Reset
```

`Copy` puts the number 4 into a separate `Snmp`. `Reset` changes only `a`. Then `b` goes from 4 to 6.
`ToSlice` returns text, so the entries are strings.

I ran these lines on the current code, and they gave `0` and `6`.

### Answer 2

The error is on the right side of the second line: it reads `s.MuxFramesSent` instead of
`s.MuxFramesReceived`. A copy must keep the value of every counter, and this one gets the value of its
neighbour.

An input that shows it is `Snmp{MuxFramesSent: 13, MuxFramesReceived: 14}`. With the current code the
copy has 13 and 14. With the changed line it would have 13 and 13.

`ToSlice` would be wrong too, even on the original object, because it starts with
`snmp := s.Copy()`.

This answer is a prediction from reading the code. I did not run the changed line.
