# Not claimed

- No speed or storage advantage over DVC. Nothing has been measured yet.
- No protection against someone who can write to the store and also change the recorded digests.
- An existing object is trusted when the same content is stored again. Only `get`, `check`, `verify` and
  `audit` detect damage.
- `audit` does not report a reference to a record of the wrong kind, a `supersedes` that names an artifact
  with another name, or an object that no artifact uses. Nothing else should write to the ledger while it
  runs.
- If the computer stops, or the disk fails, in the moment between storing content and publishing its
  record, `add` can leave content without a record. Running it again completes the record.
- Secrets are looked for only in web addresses. A password typed into a command or a setting is stored as
  it is.
- Settings come back as plain JSON values: a tuple loads as a list, and `1.0` loads as `1`. The ID is the
  same.
- A record says what someone recorded. It does not prove that the run happened that way.
