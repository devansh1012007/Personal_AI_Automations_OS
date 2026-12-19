# ADR-0064: The skill secrets channel — deliver through the workspace, not the environment

- **Status:** Accepted (2026-12-19)
- **Context:** The claw-hub adapter refused `env_allowlist` frontmatter loudly —
  "the sandbox has no secret channel, so an env_allowlist cannot be honoured"
  (`src/paa/skills/adapters/claw_hub.py`, the `_build_contract` refusal) —
  because no channel existed: production chat dispatch passed no `secret_broker`
  at all, and the RFC's prescribed proxy had no sandbox-side half. The RFC's
  "Secure Secret Querying" rule (§786) prescribes
  `system_call.get_secret("TARGET_KEY")` — the host core intercepts
  the call, validates permissions, decrypts in memory, and passes the primitive
  string to the container's volatile cache for that single operation. The
  `SecretBroker` itself already models that flow host-side
  (`src/paa/skills/secrets.py:370`: "Skills never hold a reference to it — they
  emit a `get_secret` system call"), and the store seals secrets with Fernet
  (`src/paa/skills/secrets.py:41`) under `PAA_HOME`'s vault, audit-logging each
  access; what was missing was the delivery leg into the sandbox.
- **Decision:** Deliver rather than refuse.
  1. **Chat dispatch wires a production SecretBroker** — a store under
     `PAA_HOME`'s vault, Fernet-sealed when `cryptography` is present
     (`src/paa/skills/secrets.py:41`), audit-logged per access. The passphrase
     comes from `PAA_SECRET_PASSPHRASE` (`src/paa/skills/secrets.py:448`);
     without it a per-store random key is written beside the store, which the
     module itself names as key-at-rest-next-to-data
     (`src/paa/skills/secrets.py:475`) — set the env var for a real trust
     boundary. The adapter never sees the raw broker: it receives the narrowed
     `SecretProvider` protocol (`src/paa/skills/adapters/base.py:46`), because
     the broker needs permission grants and a requester identity an adapter has
     neither of.
  2. **claw_hub accepts `env_allowlist`** and auto-adds `PERM_SECRET_READ`
     (`src/paa/core/types.py:760`) to `required_permissions`, so the existing
     permission-mode gates fail closed — LOCKDOWN denies secret access without a
     new rule.
  3. **Delivery is a file in the per-call workspace, not child env.** At invoke
     the adapter resolves each allowlisted name host-side — one audited broker
     access per name — writes them to a 0600 `secrets.json` inside the per-call
     writable workspace (beside `arguments.json`), and passes the path as a
     `--paa-secrets` argv flag; the workspace is wiped in the existing
     `finally`. Secrets are deliberately NOT placed in the child environment
     because `/proc/<pid>/environ` leaks to every grandchild — the adapter's
     own containment reasoning.
  4. **Redaction.** Revealed plaintexts are str-replaced from sandbox stdout
     and from the parsed output dict *before* the `SkillResult` is built: a
     skill that prints its delivered secret must not exfiltrate through the
     result. The result reaches the model prompt — blessed egress the
     `NET_EGRESS` gate never sees — so redaction at this seam is the control
     that matters.
  5. **Install-time opt-in.** A skill declaring `env_allowlist` requires an
     explicit allow-secrets activation, mirroring the `allow_unverified`
     precedent (`src/paa/marketplace/installer.py:123`): declaring secret
     access is a claim the operator confirms, not a default they inherit.
- **Consequences:** Plaintext now exists transiently on disk — weaker than the
  old absolute "skills never see secrets" claim, and security-model §12
  (`docs/security/security-model-and-trust-boundaries.md:129`, "Secret
  hygiene") is rewritten to say precisely this. The subprocess backend is a
  confused-agent guard, not a hostile-agent one: read-only mounts and network
  denial are unenforced there, and real containment remains the Docker
  backend. Delivery is authorized access with an audit row, not containment.
  The full RFC §786 `system_call` proxy remains the long-term channel and this
  ADR records the deviation. Marketplace-provider skills inherit the channel
  through the claw delegation unchanged.
- **References:** `docs/Core Architecture Specification and Production
  Runtime RFC.md` §786 (the `system_call.get_secret` proxy);
  `docs/security/security-model-and-trust-boundaries.md` §12; ADR-0063 (the
  bearer-resolution seam this channel also serves).
