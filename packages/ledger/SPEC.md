# Artifact ledger

## Problem

A result can be trusted only if the exact data, model and settings behind it can be found again. The
ledger gives every artifact a name derived from its content and records what it was made from.

## Status

The object store and content hashing below are built. Lineage records and the comparison with DVC are
not built yet.

## Behaviour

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
