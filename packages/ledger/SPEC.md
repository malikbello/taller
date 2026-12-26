# Artifact ledger

## Problem

A result can be trusted only if the exact data, model and settings behind it can be found again. The
ledger gives every artifact a name derived from its content and records what it was made from.

## Status

Everything below is built. The comparison with DVC is not built yet.

## Objects

Each statement is covered by a test in `tests/test_store.py`.

1. A digest is `sha256:` followed by 64 lower-case hex digits. Any other form raises `ValueError`, so a
   digest can never name a path outside the store.
2. `hash_file` reads in chunks, so memory use does not grow with file size.
3. `hash_tree` is the SHA-256 of one line per file, `<digest> <size> <path>`, sorted by path. Paths use
   `/` and Unicode NFC. Times and empty folders do not change it. Names and content do.
4. `hash_tree` refuses symbolic links, Windows junctions and names with line breaks.
5. Identical content is stored once, at `objects/<first 2 hex>/<other 62 hex>`.
6. An object appears only when it is complete. A failed write leaves nothing behind.
7. Many callers can store the same content at the same time.
8. `get` checks content before it replaces the target. Damaged content raises `CorruptObjectError` and
   leaves the target as it was.
9. `verify` re-hashes the whole store and lists damaged objects.

## Records

The format is fixed by decision record [0001](../../docs/adr/0001-ledger-record-format.md). Each
statement is covered by a test in `tests/test_records.py`.

1. A record's ID is the SHA-256 of its RFC 8785 canonical JSON. The order of settings and of `supersedes`
   does not change it. The order of inputs and outputs does.
2. A record that breaks a rule of the format raises `RecordError`, which names the field. Nothing is
   written.
3. A value must have exactly its declared type. A check result of `"no"` or `1` is refused.
4. Absolute paths, home folders and network paths are refused in every text field, at any depth.
5. Web addresses with a user name, a password, or a parameter named like a token or key are refused. The
   error never repeats the address.
6. A decision can pass only if every check passed.
7. A record may refer only to artifacts that are already in the store.
8. `load` checks the content against the ID and applies every rule again.

## Lineage

Covered by `tests/test_lineage.py`. `Lineage` answers which runs made an artifact, what went into it and
what was made from it, at any distance. Failed runs and `supersedes` are not lineage. Runs can form a
loop, such as pack and unpack. Queries still end, and an artifact is never part of its own answer.

## Approval

Covered by `tests/test_approval.py`.

1. An artifact is approved when its latest decision passed. Decisions that carry the same latest time and
   disagree do not approve it.
2. An approved artifact is out of use when another approved artifact replaces it, directly or through a
   chain of versions that need not be approved.
3. If the replacement is refused later, the earlier approved version is in use again.
4. `approved` raises `AmbiguousApprovalError` when more than one artifact remains.

## Audit

Covered by `tests/test_audit.py`. `audit` lists every problem in one pass and changes nothing: corrupt
records, missing references, missing or corrupt content, wrong sizes and stray files. A corrupt record
gives no second problem. No problem contains an absolute path.

## Recording

Covered by `tests/test_recording.py`.

1. `recording` stores a run when its block ends: as succeeded, or as failed when the block raises any
   exception, which then continues unchanged.
2. Anything that a record cannot hold is refused before the work starts. A bad link is refused at the
   call.
3. Settings are recorded as they were at the start.
4. When the clock jumps backwards, the run ends at the second it started.

## Command line

Covered by `tests/test_cli.py`. `taller-ledger --ledger DIR` has the commands `add`, `show`, `list` and
`get`.

1. It returns 0 when it worked, 1 with one `error:` line when the ledger or a file refused, and 2 for
   wrong usage.
2. A refused record leaves no new content in the store.
3. Output is UTF-8 on any console. Characters in a version that are not printable are listed as escapes.
