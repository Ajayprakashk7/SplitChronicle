# SplitChronicle

**A test set should stay held out, even after your dataset changes.**

[![Verify](https://github.com/Ajayprakashk7/SplitChronicle/actions/workflows/verify.yml/badge.svg)](https://github.com/Ajayprakashk7/SplitChronicle/actions/workflows/verify.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

An offline Python CLI that tracks training and evaluation membership across
dataset versions. Especially useful for repeatedly refreshed tabular datasets,
and applications where multiple records belong to the same patient, customer,
device or document. No runtime dependencies or network access.

| Dataset version | Sample A | Sample B |
|---|---|---|
| v1 | train | **test** |
| v2 | train | absent |
| v3 | train | **train — blocked** |

A current-file duplicate checker can miss this. SplitChronicle remembers
every recorded ID and optionally group, including records absent in an
intermediate version. It also blocks the reverse: previously exposed
samples or groups entering the held-out test set.

## Install

Download the Python application archive from [Releases](https://github.com/Ajayprakashk7/SplitChronicle/releases).
Requires Python 3.10+ on macOS, Linux or Windows. No installation needed:

```sh
python splitchronicle-1.0.0.pyz --help
```

Alternatively clone and run `python -m splitchronicle --help` from the repo,
or install from source with `python -m pip install .`. This project is not
published on PyPI. In examples below use `python -m splitchronicle` or
substitute the archive path.

## Quick start

1. Prepare a UTF-8 CSV with stable, unique record IDs and exact partition
   labels (`train`, `validation`, `test`). Include an immutable group identifier
   if entities have multiple samples. Only fields explicitly selected for
   the freeze are compared by value.
2. Create a random key and a new private history ledger. Back up both in
   private storage outside source control. Use a predictable, non-sensitive
   revision label.

```sh
python -m splitchronicle keygen --key project.key
python -m splitchronicle init --ledger project.sqlite --key project.key \
  --id-column id --split-column split --group-column group --freeze-column label
python -m splitchronicle record --ledger project.sqlite --key project.key \
  --csv examples/v1.csv --revision v1
python -m splitchronicle record --ledger project.sqlite --key project.key \
  --csv examples/v2-clean.csv --revision v2
python -m splitchronicle check --ledger project.sqlite --key project.key \
  --csv examples/v3-contaminated.csv
```

`check` is read-only; `record` rechecks under a database transaction and
only adds a revision if it passes. Use record **before** training/exposure,
and train on the exact checked input, not an independently regenerated file.
A failed revision never advances history. Small refreshes read candidate
identities through bounded indexed queries rather than materializing the
entire history in Python; whole-ledger group/holdout consistency is still
checked, and large refreshes use a sequential scan.

Try the supplied fully packaged demonstration:

```sh
python tools/build_zipapp.py
python tools/demo.py
# v1: recorded (2 train, 1 test)
# v2: recorded (3 train, 1 test)
# v3: blocked; held-out ID and group became exposed
# History contains only v1 and v2.
```

## Policy

- Train and validation are both considered **exposed**. Test is held out.
- Every CSV row needs a unique, stable ID. Group isolation is optional, but
  mandatory for records from shared entities. When a group column is
  configured, missing values and changing an existing ID's group are rejected.
- Test membership is frozen after the first accepted version. For intentional
  test additions/removals, supply `--allow-holdout-change` for that invocation.
  This never overrides prior exposure, group isolation or frozen field changes.
- Repeat `--freeze-column` at initialization for exact selected test-field
  fingerprints (for example a label and a content checksum). Changes are
  blocked even after the record was absent. Without these fields, no content
  comparison is performed.
- A successful first check reports `baseline_candidate`, not proven history.
- Exact, case-sensitive string comparison; leading/trailing spaces in identifiers
  rejected. Unicode normalization and fuzzy matching are deliberately absent.
  Normalize/canonicalize stable IDs upstream consistently before first use.
- Use a separate ledger per independent evaluation policy. You cannot silently
  change the columns or key within an existing ledger.

## Automation and reports

Exit codes: **0** valid candidate/recorded, **1** policy violation, **2**
invalid input or unavailable ledger; argument usage errors use stderr.
All normal results are JSON, suitable for CI and notebooks. Each violation
has a code, count and up to 20 one-based *logical data row* positions (excludes
header, not physical file lines). Counts are rule occurrences, not unique
people or records; membership changes count added plus removed test IDs.
`history --ledger project.sqlite --key project.key` lists only recorded
revision labels, counts and UTC timestamps.

A CI gate should load its **private, durable** ledger from a controlled
environment and invoke `check`. Do not commit the ledger/key, upload as
public CI artifacts or let untrusted pull requests access either.
Only one authorized process should run `record` on a candidate snapshot
before exposure; the transaction serializes competing updates. See
[operational notes](docs/OPERATIONS.md) and [research](docs/RESEARCH.md).

## Limitations

This is an audit of explicit, truthful IDs and group labels plus optional
exact field fingerprints. It is not an anonymizer, proof of independence,
cryptographically authenticated append-only log, model training monitor,
near-duplicate detector, or statistical guarantee. It cannot know what
occurred before the initial baseline, outside recorded snapshots, or if
IDs were reassigned. It does not inspect model code, detect preprocessing
leakage, protect against tampered databases or evaluate legal compliance.

All input and output stays local; the SQLite ledger retains keyed fingerprints
and revision metadata, which are still sensitive. The key is separate and
never written to the database. Key and DB must be protected and backed up
together. Maximum CSV: 64 MiB, 200,000 logical rows; supported distinct
history: up to 1 million IDs and 1 million groups, 10,000 revisions.
The process uses memory to index current/history identities.

## Contribute

Run `python -m unittest discover -s tests -v` and the packaged demo before
submitting a change. Bugs with synthetic reproduction cases are welcome.
See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
