# 0001. Ledger record format

Date: 2026-12-25
Status: accepted

## Context

Every subsystem stores the names of artifacts and looks up what they were made from. The form of those
names is hard to change once other packages hold them, so it is fixed before anything depends on it.

## Decision

The ledger holds three kinds of record.

| Record | Answers | Fields besides `schema` and `kind` |
|---|---|---|
| `artifact` | What is this? | `type`, `name`, `version`, `content`, `licence`, `supersedes` |
| `run` | How was it made? | `inputs`, `outputs`, `command`, `code`, `settings`, `seed`, `environment`, `sources`, `started`, `ended`, `status` |
| `decision` | Why was it allowed into use? | `artifact`, `checks`, `outcome`, `reason`, `decided` |

1. A record's ID is the SHA-256 of its text in the canonical JSON form of RFC 8785. The ID is not stored
   inside the record.
2. An artifact record holds only facts that are the same every time. The same document, fetched twice,
   gets the same ID. Times and web addresses belong to the run record.
3. Records are never edited or deleted. A new version names the ones it replaces in `supersedes`. A
   mistake is corrected by a new record.
4. A record may refer only to records that already exist, so history cannot contain a loop.
5. Each record is one small file, `records/<first 2 hex>/<other 62 hex>.json`, kept in Git. Content is
   kept in the object store. Any search index is rebuilt from the records.
6. Records hold no user names, computer names or absolute paths.
7. Times are UTC, to the second, and end in `Z`.
8. Web addresses start with `https://` and hold no user name, password, token or key.
9. Every value has exactly the declared type. A check result is `true` or `false` and nothing else.

## Consequences

- Two people can add records at the same time without a merge conflict, because no file is shared.
- Changing any record changes its ID and breaks every reference to it, so tampering shows. A signed
  release tag fixes the whole set at that moment.
- Adding or renaming a field needs a new `schema` number. Old records stay readable.
- Export to OpenLineage and in-toto can be added later without changing the records.
