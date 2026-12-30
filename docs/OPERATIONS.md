# Safe operation

- Establish one ledger per dataset/evaluation policy. Start with a baseline
  collected before any subsequent exposure. Historical exposures not documented
  by the operator cannot be recovered. Never reset a production ledger to make
  a failed check pass.
- Use stable, canonical IDs and group IDs from your own data governance system.
  A different patient ID, data re-identification, transformed IDs or incorrect
  source records may evade matching. Split labels are exact lowercase strings.
- Pass a stable CSV snapshot and use the same exact file after validation.
  The bounded reader detects common in-place file changes, not hostile races.
  A preview check is not a reservation; record transactionally before training.
- Keep all ledger/key files in a private, access-controlled directory. On Unix
  generated files use mode 0600; key reads reject group/other mode bits.
  This is not an ACL audit (including NTFS and macOS inherited ACLs); protect
  the directory with OS-specific controls. Do not run on hostile local files.
- The ledger uses ordinary SQLite, not encrypted storage or a tamper-proof log.
  The HMAC key prevents simple public digest guessing absent the key, but
  repeated fingerprints reveal membership relationships and cannot guarantee
  anonymity. Back up the key and ledger securely; do not share the pair.
- Keep the ledger on a local filesystem supporting SQLite locking. Do not
  manually edit it or concurrently copy it mid-write; use SQLite's backup API
  with a trusted administrative tool, or quiesce all writers for a file backup.
  Restoring an old backup loses later exposure evidence: reconcile before use.
- On failure investigate the reported row positions and compare against your
  private source data. Correct the dataset; do not bypass a historical crossing.
  An exposed test group cannot be made historically unseen by changing its name.
- For an entirely new, deliberately independent evaluation protocol, establish
  fresh IDs/holdout with documented provenance, not a manufactured clean history.
- Resource usage scales with the recorded distinct IDs and groups. The
  published limits are input bounds, not guarantees of performance on every
  machine. Use stable export snapshots sized within those limits.
