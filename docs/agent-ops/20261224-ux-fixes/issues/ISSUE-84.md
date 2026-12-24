# #84: daemon.json grants --host-uds=all to sandbox workers

Labels: security, priority: medium, area: sandbox

**Where:** `deploy/docker/daemon.json`, line 6 (audit ledger LOW, marked WONTFIX-DOCUMENTED)

**Problem:** `--host-uds=all` gives untrusted sandbox workers access to every host Unix domain socket. The workers need only specific sockets.

**Suggested fix**
- [ ] Replace `all` with an explicit list of the sockets the workers need.
- [ ] Add a deployment test that fails if `all` comes back.

