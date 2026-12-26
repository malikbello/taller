# Results, 26 December 2026

The rules are in [PLAN.md](PLAN.md). Each cell shows how many of ten faults were noticed.

| Damage | Ledger audit | DVC and Git in place | Fresh clone, verified pull |
|---|---|---|---|
| Content: one bit flipped | 10 | 0 | 10 |
| Content: cut in half | 10 | 0 | 10 |
| Content: emptied | 10 | 0 | 10 |
| Content: deleted | 10 | 10 | 10 |
| Content: replaced by another file | 10 | 0 | 10 |
| Metadata: one bit flipped | 10 | 10 | 10 |
| Metadata: cut in half | 10 | 10 | 10 |
| Metadata: emptied | 10 | 10 | 10 |
| Metadata: deleted | 8 | 10 | 10 |
| Metadata: replaced by another file | 10 | 10 | 10 |
| **All 100** | **98** | **60** | **100** |

No check reported a problem in the ten projects without damage.

## What explains it

- DVC trusts a cached file for as long as it is read-only, and does not hash it again. In a separate test
  with one flipped bit, `dvc checkout` handed out the damaged file and `dvc status` still said that
  everything was up to date.
- DVC notices everything when a fresh clone pulls from a remote that has `verify = true`. That setting is
  off by default for most remotes.
- The audit missed two deleted records. No other record referred to them, so nothing showed that they had
  existed. Git notices this, because each commit lists its files.

## Limits

- One system: Windows 11, Python 3.13, DVC 3.68.0. Other systems have not been tried.
- The kinds of damage have equal weight, so 98% is not a rate for real failures.
- The laws are downloaded again when they are not on disk. If the Publications Office changes a page, its
  digest no longer matches and the comparison stops.
- `dvc data status` can wait for ever when a Git object is damaged. The Git checks run first and notice
  that damage, so this did not affect the counts.

## Run it again

It takes about five minutes, and downloads about 4 MB of laws the first time.

```sh
uv run taller-gates reproduce ledger
```
