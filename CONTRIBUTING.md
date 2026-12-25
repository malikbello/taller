# Contributing

1. Open an issue first for anything larger than a small fix.
2. Create a branch. `main` accepts pull requests only.
3. To start a subsystem from `items.toml`, run
   `uvx copier copy templates/subsystem packages/<package>`.
4. Write the acceptance tests before the code.
5. Run `uv run python scripts/check.py` before you push. CI runs the same script.

Versions follow [Semantic Versioning](https://semver.org/). Releases come from signed tags. Decisions
that are hard to reverse are recorded in `docs/adr`.
