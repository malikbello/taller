# Changelog

This project follows [Semantic Versioning](https://semver.org/).

## Unreleased

- Workspace, shared checks, CI, CodeQL, dependency audit, SBOM and release workflow.
- `taller-gates`, which checks that every subsystem states a reproducible claim.
- Template for new subsystems.
- `taller-ledger`: content hashing and a content-addressed object store.
- `taller-ledger`: artifact, run and decision records, and the store that keeps them.
- `taller-ledger`: lineage queries, the approved version of a name, an audit of a whole ledger, a recorder
  for runs, `RecordStore.check`, `ObjectStore.size` and the `taller-ledger` command.
