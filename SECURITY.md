# Security policy

## Supported versions

| Version | Security fixes |
| --- | --- |
| 4.2.x | Yes |
| < 4.2 | No |

## Reporting a vulnerability

**Please do not open a public issue.** Use GitHub's private vulnerability reporting:
open the repository's **Security** tab and choose **Report a vulnerability**.

Include the affected version or commit, your platform and sandbox backend, reproduction
steps, and the impact you observed. Never include real credentials.

## What to expect

These are targets for a single-maintainer project, not a contractual guarantee.

| Step | Target |
| --- | --- |
| Acknowledgement | 7 days |
| Initial assessment | 14 days |
| Fix or mitigation plan for confirmed high-severity issues | 30 days |

Please allow a fix to be released before disclosing publicly.

## Scope

Of particular interest: sandbox escapes, signature or attestation verification bypasses,
marketplace package verification bypasses, credential broker leaks, ledger tampering that
goes undetected, and API authentication bypasses.

## Signing-key trust model (attested change bundles)

- Real signatures use Ed25519 and need the `paa[attest]` extra.
- The key file holds the private half. It is created with mode `0600`, and on POSIX hosts a
  group- or world-readable key file is refused.
- A bundle carries its own public key. Without `paa verify --trust <key>` a passing result
  means *intact*, not *trusted*: it is reported as a self-asserted key.
- Obtain the key you pin through a channel independent of the bundle.
- The HMAC fallback is symmetric, so anyone who can verify can also forge. It is refused
  unless explicitly opted into and must not be relied on as proof of origin.

If a signing key may be exposed, stop using it, generate a new one, tell reviewers to replace
their pin, and treat signatures made with the old key as unproven.
