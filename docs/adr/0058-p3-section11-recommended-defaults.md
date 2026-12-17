# ADR-0058: The §11 nine decisions — the plan's recommended defaults, proposed (owner confirms each)

## Status

**Proposed** (not accepted). *Recorded 2026-12-17 by the 20261217-p3-runnable-drills
campaign: Phase 3's real run is operator-gated on a model key, so the §11
decisions the plan schedules for P3-7 are recorded here as the recommended
defaults `docs/plans/2026-12-15-paa-next-phases.md` §5 itself carries —
each a hypothesis until the owner confirms, at which point the status line
of each numbered item flips to Accepted and the ADR's status follows. No
code or config is wired to any of these defaults; this ADR is the operator's
decision sheet.*

## The nine, with the plan's recommended default and its consequence

1. **Initial harness — Claude Code first, Factory droid second** (revisit
   after pilot-team interviews; the droid spike is plan P5-A). Consequence:
   the adapter that already exists is exercised first.
2. **Signing trust model — user-managed local keys for the pilot**;
   OIDC/Sigstore deferred to P7 (team scale). Consequence: no CA/vendor
   dependency before a pilot proves demand.
3. **Capture tier — T1 acceptable for exploratory work; T2 required for
   anything a repository policy marks privileged.** Consequence: the policy
   file, not the operator, is the tier authority.
4. **Repository identity — origin remote URL plus root commit hash**;
   worktrees resolve to the main repository identity. Consequence: identity
   survives clones, dies on rewrites (as it should).
5. **Required checks — declared in the repository policy file**, command
   and version pinned there. Consequence: the gate's authority is the file
   in the repo, not a wiki page.
6. **Retention — 90 days local and in CI artifacts, configurable.**
   Consequence: the default is a policy knob, not a hardcoded constant.
7. **Redaction — secrets scanner before signing**; the redacted classes are
   listed in the bundle. Consequence: a redacted bundle says what it
   redacted.
8. **Remote execution — no.** Local runner plus CI until a pilot
   demonstrates need. Consequence: no hosted runner surface to defend.
9. **Buyer — platform engineering or security lead as the working
   hypothesis**; validate in the P6 interviews before spending on packaging.

## What would flip any of them

The pilot's pre-registered metrics (P6-2) and the interviews (P6-4) — not
convenience. Each flip is a new ADR superseding the corresponding line.
