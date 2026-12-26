# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## Unreleased

- Workspace, shared checks, CI, CodeQL, dependency audit, SBOM and release workflow.
- `taller-gates`, which checks that every subsystem states a reproducible claim.
- Template for new subsystems.
- `taller-ledger`: content hashing and a content-addressed object store.
- `taller-ledger`: artifact, run and decision records, and the store that keeps them.
- `taller-ledger`: lineage queries, the approved version of a name, an audit of a whole ledger, a recorder
  for runs, and the `taller-ledger` command with `add`, `show`, `list` and `get`.
- `taller-ledger`: `RecordStore.adding` stores a record only if the block it wraps succeeds,
  `ObjectStore.check` checks one object in place, and `ObjectStore.put` can require an expected digest.
- `taller-ledger`: a comparison with DVC 3.68.0 on damaged copies of six EU laws, and the first measured claim.

### Fixed

- `taller-ledger`: records refuse paths joined to an option or a redirect, network paths with forward
  slashes, and web addresses with spaces or control characters.
- `taller-ledger`: `verify` ignores files and folders that are not objects, `list` reports a file in place
  of the records folder, and commands work when standard output is closed.
