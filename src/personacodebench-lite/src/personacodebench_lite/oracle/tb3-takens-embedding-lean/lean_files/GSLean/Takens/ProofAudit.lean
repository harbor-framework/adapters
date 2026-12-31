import Lean

open Lean Elab Command

/--
`#takens_audit name` checks what the declaration `name` finally rests on.

* Allowed: `propext`, `Classical.choice` and `Quot.sound`, or nothing at all.
* The check is transitive: it follows every declaration that `name` uses.
* Success is silent. Anything else is an error, which stops the build: either
  `takens audit: disallowed dependencies: ...`, with full names in sorted order, or
  `takens audit: unknown declaration: ...` when the name does not resolve.
-/
elab "#takens_audit " name:ident : command => do
  let declaration ←
    try liftCoreM <| realizeGlobalConstNoOverloadWithInfo name
    catch _ => throwErrorAt name "takens audit: unknown declaration: {name.getId.toString}"
  let allowed := [``propext, ``Classical.choice, ``Quot.sound]
  let found ← liftCoreM <| collectAxioms declaration
  let disallowed := (found.filter (!allowed.contains ·)).map (·.toString)
  unless disallowed.isEmpty do
    let names := ", ".intercalate (disallowed.qsort (· < ·)).toList
    throwErrorAt name "takens audit: disallowed dependencies: {names}"
