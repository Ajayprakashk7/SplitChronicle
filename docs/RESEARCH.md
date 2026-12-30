# Why this exists

**Problem:** current train/test isolation does not establish historical isolation.
A sample may disappear for one release and later enter a training or validation
set after it was a test sample, or the reverse. A random split with a fixed seed
can change membership after reorder/add/delete. An evaluation group can also
cross the boundary under a new sample identifier.

Evidence and comparison (checked 30 December 2026):

- [scikit-learn issue #30992](https://github.com/scikit-learn/scikit-learn/issues/30992):
  stable ID-based split proposal describes why reordering or adding a row changes
  random splits despite using the same seed. Stable splitting helps prevention but
  does not recover a history of prior exposure.
- [scikit-learn common pitfalls](https://scikit-learn.org/1.8/common_pitfalls.html):
  evaluation estimates can be misleading when information from held-out data
  influences training.
- [BiomedParse issue #112](https://github.com/microsoft/BiomedParse/issues/112):
  issue reporter describes possible patient overlap across image splits; this
  demonstrates why an entity ID can matter beyond row ID. The report is not an
  independently verified finding about that model.
- [Splitcheck](https://github.com/jmweb-org/splitcheck) and
  [Splitguard](https://github.com/alisahaf70/splitguard) compare current files for
  overlaps. [LeakLens](https://github.com/cagin2245/LeakLens) also covers ID and
  temporal validation; [Deepchecks](https://docs.deepchecks.com/stable/nlp/auto_checks/train_test_validation/plot_train_test_sample_mix.html)
  checks current samples. Use those tools for their broader checks.
- [StableHashSplit](https://github.com/BaraaHazzaa/stable-hash-splitter) assigns
  a stable partition using IDs. This is complementary: existing pipelines still
  need to know what was exposed before adopting a splitter.
- [EvalRepro](https://github.com/seva9523/EvalRepro) fingerprints evaluation
  inputs and compares manifests; useful for reproducibility. SplitChronicle
  instead tracks cumulative exposure of explicit IDs and groups across recorded
  releases, including IDs missing from intermediate revisions.

The design combines an offline CLI with a local SQLite ledger, HMAC-keyed exact
identity comparisons, immutable policy, strict holdout membership by default,
optional exact field freeze, and atomic check-and-record. It does not claim to be
the first such tool, or to detect all forms of leakage. No external adoption or
performance improvements are claimed; these tests use synthetic data only.
