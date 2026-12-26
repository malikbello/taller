# Not claimed

- No speed or storage advantage over DVC. Neither has been measured.
- Not better than DVC at noticing damage in every case. A fresh clone with a verified pull found every
  fault in the [comparison](benchmarks/RESULTS.md), and the audit missed two of 100.
- No repair. DVC can restore content from a sound remote. The ledger keeps one copy.
- No protection against someone who can write to the store and also change the recorded digests.
- An existing object is trusted when the same content is stored again. Only `get`, `check`, `verify` and
  `audit` detect damage.
- `audit` does not report a reference to a record of the wrong kind, a `supersedes` that names an artifact
  with another name, or an object that no artifact uses. Nothing else should write to the ledger while it
  runs.
- `add` can leave content without a record if the computer stops between storing the two, or if the checked
  record cannot be put in its place. Running it again, once the cause is gone, completes the record.
- `list` cannot know that a record is missing. `audit` finds one that another record refers to.
- Paths in text are found by their form. A path in an unusual form can be missed.
- Secrets are looked for only in web addresses. A password typed into a command or a setting is stored as
  it is.
- Settings come back as plain JSON values: a tuple loads as a list, and `1.0` loads as `1`. The ID is the
  same.
- A record says what someone recorded. It does not prove that the run happened that way.
