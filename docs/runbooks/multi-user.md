# Runbook: several humans on one PAA host

## Status

Operational guidance (2026-12-19). Nothing here is a multi-user feature; it is
the honest way to run what exists today. The real design is
`docs/plans/2026-11-27-multi-user-design.md` (status DESIGN — `docs/plans/2026-11-27-multi-user-design.md:3`),
and it is gated behind "no team features before single-user daily use is
proven" (`docs/plans/2026-11-27-multi-user-design.md:4`).

## The honest starting point

PAA is single-user, single-machine by design:
`docs/security/security-model-and-trust-boundaries.md:9` — "PAA is
**single-user, single-machine, local-first**. There is no authentication, no
multi-tenancy". No code authenticates users. The API token authorizes "the
local operator", not a person; treat any scheme where two humans share one
PAA_HOME as unsupported.

## The supported pattern: one OS user + one PAA_HOME per person

`PAA_HOME` re-roots everything. `src/paa/config.py:59` (`_default_home`)
resolves it from the environment, falling back to `~/.paa`
(`src/paa/config.py:67`), and `_propagate_home`
(`src/paa/config.py:1345` — "Re-root storage paths when ``home`` is
overridden") moves the default sub-paths under it: the ledger
(`state/paa.db`, `src/paa/config.py:1358`), the vault (`vault`,
`src/paa/config.py:1362`), and the workspaces (`workspaces`,
`src/paa/config.py:1363`). The skills tree follows — the importer drops
harness skills into `PAA_HOME/skills/personal/<name>/`
(`src/paa/skills/importer.py:9`) — and so does the API token: it resolves from
`PAA_HOME/api-token` (`src/paa/config.py:1266`), so it is per-home and isolates
correctly. Two invocations with different `PAA_HOME` values share nothing at
the PAA layer: no ledger rows, no vault, no skills, no workspaces, no token.

Concretely: either one systemd service per person, or a shell profile line per
person exporting `PAA_HOME=/home/<user>/.paa`, plus
`PAA_SECRET_PASSPHRASE` taken from each user's own secret manager
(`src/paa/skills/secrets.py:448` reads it; without it a per-store random key
lands beside the store, which the module itself calls
key-at-rest-next-to-data — `src/paa/skills/secrets.py:475` — so pass the
env var in for a real trust boundary). Initialize each home sequentially (see
the race below) before daily use.

## Shared-host collision inventory

These are real, present-tense properties of one host running several PAA
homes:

- **Model provider API keys are host-global env vars.** Every home's runtime
  reads the same provider key from the environment, so spend attribution and
  quota are shared. Do not share one key across users if spend attribution
  matters — give each home its own key in its own environment.
- **The Docker socket is root-equivalent.** The docker group grants
  root-equivalent access to anyone in it; ADR-0024 records the same fact for
  its own socket ("The socket is host root and that is accepted deliberately",
  `docs/adr/0024-docker-socket-and-gvisor-containment.md:59`). Per-user Docker
  contexts, or dropping to the subprocess sandbox backend for untrusted users,
  keep one person's containers from being another's root.
- **First-use key-generation race.** Two users initializing the *same*
  `PAA_HOME` concurrently can clobber each other's generated key material
  (each store writes its key on first open). The fix is procedural:
  initialize each home sequentially, once, before two humans share the host.
- **The API token is fine.** It is per-home (`PAA_HOME/api-token`,
  `src/paa/config.py:1266`), generated mode 0600, so it isolates correctly
  under one-home-per-person. Non-loopback binds refuse to start without an
  explicit token (`src/paa/config.py:1268` area) — keep them loopback.
- **Ambient channel allowlists may name harness paths** that assume one home.
  A trigger allowlist written for `~/.paa` will not point at
  `/home/<other>/.paa`; review each per-user allowlist before enabling
  ambient intake for that user.

## When to graduate

Move to the real design (`docs/plans/2026-11-27-multi-user-design.md`) when
the governance gate lifts — single-user daily use proven — and not before.
Until then, one-home-per-person is isolation by OS-user and by filesystem
rooting; it is not, and does not claim to be, authentication. No code
authenticates users: the API token authorizes "the local operator", and on a
host with several humans that means "whoever holds that home's token file".
