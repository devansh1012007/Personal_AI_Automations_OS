# #85: Unpinned marketplace fetch returns the lexicographically last version, not the newest

Labels: bug, priority: medium, area: marketplace

**Where:** `src/paa/marketplace/registry_client.py`, around line 414 (audit ledger LOW, marked WONTFIX-DOCUMENTED). Line numbers may have moved since the ledger was written.

**Problem:** When `fetch(..., version=None)` runs, it picks the last entry after sorting strings. As strings, `1.9.0` sorts after `1.10.0`, so a user who didn't pin a version can get an older package. I have not reproduced this by running the code. It comes from the audit ledger and needs confirming.

**Suggested fix**
- [ ] Sort with a real version parser (`packaging.version.Version` or a semver library) before choosing the latest.
- [ ] Add a regression test with `1.9.0` and `1.10.0` in the index.
- [ ] Reopen the wontfix row. Sorting strings isn't a deliberate choice for version selection.

