# taller-gates

Every subsystem in `packages/` carries a `claim.toml` and a `NOT_CLAIMED.md`.

- `taller-gates claims` checks that each file is complete and matches `items.toml`.
- `taller-gates reproduce <package>` runs the command in `claim.toml` and compares the numbers it
  prints with the numbers the file states.

A subsystem may say `status = "done"` only when its claim, metric, baseline version, command and
both numbers are filled in.
