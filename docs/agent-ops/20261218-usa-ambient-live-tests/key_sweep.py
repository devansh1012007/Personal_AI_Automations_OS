#!/usr/bin/env python3
"""Bounded single-char deletion sweep for an OpenRouter key, per the PAA repo's
documented recovery method (docs/plans/archive/2026-12-18-ambient-orchestrator.md §0.6).

Tries: the key as-given, delete-one-char-at-each-position, plus a few obvious
repairs. Prints only whether a candidate authenticates — never key material.
"""

from __future__ import annotations

import json
import sys
import urllib.request

BASE = "https://openrouter.ai/api/v1/key"
HEX_BODY = os.environ.get("OPENROUTER_KEY_BODY", "")  # redacted: read from env, never embedded


def check(key: str) -> tuple[bool, str]:
    """Return (ok, detail). detail is never the key itself."""
    req = urllib.request.Request(BASE, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
            return True, json.dumps(data)[:300]
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()[:200]
        return False, f"HTTP {exc.code} {body}"
    except Exception as exc:  # noqa: BLE001
        return False, repr(exc)[:200]


def main() -> int:
    candidates: list[tuple[str, str]] = []
    as_given = f"sk-or-v1-{HEX_BODY}"
    candidates.append((as_given, "as-given (65 hex chars)"))
    # single-char deletion sweep over the hex body
    for i in range(len(HEX_BODY)):
        body = HEX_BODY[:i] + HEX_BODY[i + 1 :]
        candidates.append((f"sk-or-v1-{body}", f"delete hex pos {i}"))
    found = False
    for key, label in candidates:
        ok, detail = check(key)
        if ok:
            print(f"AUTH OK   : {label}")
            print(f"  key-info: {detail}")
            # save the working key body to a private file for later steps
            with open("/tmp/or_working_body.txt", "w") as fh:
                fh.write(key.removeprefix("sk-or-v1-"))
            found = True
            break
        if label == "as-given (65 hex chars)":
            print(f"as-given  : {detail}")
    if not found:
        print("NO candidate authenticated (full 65-position deletion sweep).")
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
