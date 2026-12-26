# Plan: how much damage does each tool notice?

Written on 26 December 2026, before the first full run. A trial on three other laws, with one fault of
each kind, was used to build the script. It showed roughly what to expect. The laws below were not in it.

## Question

A stored file is damaged and nobody is told. Does the tool notice when it is asked to check?

## Data

The English text of six EU laws, downloaded from the Publications Office of the European Union and
checked against the digests in `laws.json`. Each law is stored as published, together with the plain text
that `extract_text.py` takes from it. Both tools store the same twelve files, and what made them.

Source: EUR-Lex, © European Union, <https://eur-lex.europa.eu>. Reuse is allowed when the source is
named. The laws are not part of this repository.

## Damage

Each trial damages one stored file, picked at random with a fixed seed, in a fresh copy of the project.
Times and access rights stay as they were, as they do when a disk fails.

- Five kinds: one bit flipped, second half cut off, emptied, deleted, replaced by another stored file.
- Two places: the content, and the metadata that describes it. Metadata means record files in the ledger,
  and in DVC the Git objects that hold its `.dvc`, `dvc.lock`, `dvc.yaml` and `params.yaml` files.
- Ten trials for each kind and place, so 100 in all, and ten more on projects without damage.

## Ways of checking

| Name | What runs |
|---|---|
| `ledger` | `audit` on the ledger |
| `dvc_in_place` | `git status`, `git fsck --full`, `dvc status`, `dvc status --cloud`, `dvc data status` |
| `dvc_fresh_clone` | `git clone` into an empty folder, `dvc pull` from the damaged remote, `dvc status` |

DVC keeps content in a cache and in a remote. Both copies get the same damage. The remote has
`verify = true`, which is off by default. Any difference from the result on a sound project counts as
noticed, whatever it says.

## Numbers

- `value`: share of the 100 faults that `audit` notices.
- `baseline_value`: the same for `dvc_in_place`, because it too checks one project where it is.
- `dvc_fresh_clone` is the strongest way that was found to check with DVC. Its share is stated next to
  the claim, whatever it is.

If any check reports a problem in a sound project, the run stops and has no result. The numbers are
published as they come out.

## Expected

- `audit` misses deleted records that no other record refers to, and nothing else.
- `dvc_in_place` misses changed content, because DVC trusts cached files that are still read-only.
- `dvc_fresh_clone` notices everything.

## What this does not show

The kinds of damage have equal weight here, so a share is not a rate of real failures. Speed, storage and
what each tool can repair are not measured. DVC can restore content from a sound remote. The ledger has
no second copy.
