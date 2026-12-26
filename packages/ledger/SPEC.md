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
4. `hash_tree` refuses symbolic links, Windows junctions, and names that contain a line break or are not
   valid Unicode.
5. Identical content is stored once, at `objects/<first 2 hex>/<other 62 hex>`.
6. An object appears only when it is complete. A failed write leaves nothing behind.
7. Many callers can store the same content at the same time.
8. `get` checks content before it replaces the target. Damaged content raises `CorruptObjectError` and
   leaves the target as it was.
9. `verify` re-hashes the whole store and lists damaged objects. Anything that is not an object is left out.
10. `check` checks one object without copying it and returns its size. It raises the same errors as `get`.
11. `put` with an expected digest raises `ValueError` and stores nothing if the content is different.

## Records

The format is fixed by decision record [0001](../../docs/adr/0001-ledger-record-format.md). Each
statement is covered by a test in `tests/test_records.py`.

1. A record's ID is the SHA-256 of its RFC 8785 canonical JSON. The order of settings and of `supersedes`
   does not change it. The order of inputs and outputs does.
2. A record that breaks a rule of the format raises `RecordError`, which names the field. Nothing is
   written.
3. A value must have exactly its declared type. A check result of `"no"` or `1` is refused.
4. Absolute paths, home folders and network paths are refused in every text field, at any depth. A `~`
   that stands alone inside other text is allowed, because it names nobody.
5. Web addresses with a user name, a password, a space, a control character, or a parameter named like a
   token or key are refused. The error never repeats the address.
6. A decision can pass only if every check passed.
7. A record may refer only to artifacts that are already in the store.
8. `load` checks the content against the ID and applies every rule again.
9. `adding` checks a record before its block runs and stores it only if the block succeeds.
10. Settings nested too deeply to read are refused with `RecordError`, when stored and when loaded.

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
5. A record that is added while the queries read is no error. It may be missing from that answer.

## Audit

`audit(records, objects)` returns everything wrong with a ledger as a list of `Problem`, each with a
`kind`, a `subject` and a `detail`. Except where it says otherwise, each statement is covered by a test in
`tests/test_audit.py`.

| Kind | Subject | Meaning |
|---|---|---|
| `corrupt-record` | record ID | The file does not match its ID, or matches but is not a valid record. |
| `missing-reference` | ID of the record that refers | It refers to an ID that is not in the store. The detail names the missing ID. |
| `missing-content` | artifact ID | The object store does not hold the artifact's content. |
| `corrupt-content` | artifact ID | The object store holds the content, but it is damaged. |
| `wrong-size` | artifact ID | The content is sound, but its size differs from the record. |
| `stray-file` | path in the records folder, with `/` | Any other file. |

1. One pass finds every problem. The list is sorted by kind, then subject, then detail.
2. A healthy or empty ledger gives an empty list, and so does a records folder that does not exist.
3. No file is changed or created.
4. No problem holds an absolute path, even when a damaged record does.
5. A corrupt record gives no other problem of its own, and a reference to it is not a missing reference.
6. A record that refers to the same missing ID more than once gives one problem for that ID.
7. A symbolic link or Windows junction to a folder is a stray file, and the search for stray files does
   not follow it.
8. A file in place of the records folder raises `NotADirectoryError`. A file that cannot be read raises
   `OSError`, because the audit cannot tell whether it is sound. The second case has no test.

## Recording

Covered by `tests/test_recording.py`.

1. `recording` stores a run when its block ends: as succeeded, or as failed when the block raises any
   exception, which then continues unchanged.
2. Anything that a record cannot hold is refused before the work starts. A bad link is refused at the
   call.
3. Settings are recorded as they were at the start.
4. When the clock jumps backwards, the run ends at the second it started.

## Command line

`taller-ledger [--ledger DIR] COMMAND`. `DIR` is `.ledger` unless given. Content is kept in `DIR/objects`
and records in `DIR/records`. Each statement is covered by a test in `tests/test_cli.py`.

| Command | What it does |
|---|---|
| `add FILE --type T --name N --version V --licence L --media-type M [--supersedes ID ...]` | Stores the content and its artifact record, and prints the record ID |
| `show ID` | Prints any record as one line of JSON, exactly as it is stored |
| `list [--name N]` | Prints `ID type name version` for each artifact, separated by tabs |
| `get ID FILE` | Writes the content of an artifact to `FILE` |

1. `--supersedes` takes one ID and can be given several times.
2. `list` sorts by name, then version, then ID, all as text. Runs and decisions are left out.
3. `list` shows control characters and line breaks in a version as escapes such as `\t`, so an artifact
   is always one line with four columns. `show` gives the exact value.
4. The exit code is 0 for success, 1 when the ledger or a file refused, and 2 for wrong usage, which
   includes a shortened option. A refusal prints one line on standard error that starts with `error:`.
5. The record is checked before any content is stored, so a refused `add` leaves no content behind.
   Content that was already there is never removed.
6. `list` stops with an error if any record is damaged. It never prints a partial list.
7. Output is UTF-8 with `\n` line ends on every system, whatever the console is set to.
8. `show`, `list` and `get` never create or change anything in the ledger.
9. A command works as usual when its caller has closed standard output or standard error.
