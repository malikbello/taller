# Not claimed

- No speed or storage advantage over DVC. Nothing has been measured yet.
- No protection against someone who can write to the store and also change the recorded digests.
- An existing object is trusted when the same content is stored again. Only `get` and `verify` detect
  damage.
- Secrets are looked for only in web addresses. A password typed into a command or a setting is stored as
  it is.
- Settings come back as plain JSON values: a tuple loads as a list, and `1.0` loads as `1`. The ID is the
  same.
- A record says what someone recorded. It does not prove that the run happened that way.
