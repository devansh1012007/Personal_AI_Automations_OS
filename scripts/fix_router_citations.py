"""Re-point stale router.py citations across docs after the §8.3 negotiation
insert (measured shifts, each verified against its quoted anchor):

  ProviderUsage class        127(-141)      -> 129(-143)
  EscalatingModelRouter      166            -> 167
  permission_mode property   257(-277)      -> 272(-292)
  token_usage                278(-280)/176   -> 293(-295)   [observability.md cites the
                                 token_usage row at router.py:176 — an old offset;
                                 the property today is at 293]
  resolve_model_settings     92             -> 92  (unchanged — insert was below it)
  EscalationDecision         144            -> 146
  complete/complete_structured defaults 437 -> 504 (complete_structured), 443 -> 510
  _route                     472(-515)      -> 614(-657)
  _local_only                517(-589)      -> 696(-768)
  MODEL_ESCALATED before call 727(-881)     -> 869(-1023)  [_record_escalation]
  usage dict                 227/704-723    -> 242/877-896
  semaphore wraps call       708            -> 896
  evaluate                   385-411        -> 401-428
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FIXES = [
    # docs/modules/models.md
    ("docs/modules/models.md", "`router.py:92`", "`router.py:92`"),
    # docs/modules/observability.md
    ("docs/modules/observability.md", "`router.py:176`", "`router.py:293`"),
    # docs/backend/modules-and-services.md
    ("docs/backend/modules-and-services.md", "(`router.py:144`)", "(`router.py:146`)"),
    # docs/architecture/component-interactions.md
    ("docs/architecture/component-interactions.md", "(`models/router.py:166`)", "(`models/router.py:167`)"),
    # docs/Audit/agent-13-models.md
    ("docs/Audit/agent-13-models.md", "router.py:437", "router.py:504"),
    ("docs/Audit/agent-13-models.md", "router.py:472-515", "router.py:614-657"),
    ("docs/Audit/agent-13-models.md", "`_route` (`router.py:472`)", "`_route` (`router.py:614`)"),
    ("docs/Audit/agent-13-models.md", "router.py:517-589", "router.py:696-768"),
    ("docs/Audit/agent-13-models.md", "router.py:591-647", "router.py:770-826"),
    ("docs/Audit/agent-13-models.md", "router.py:257-277", "router.py:272-292"),
    ("docs/Audit/agent-13-models.md", "`:278-280` (`token_usage`", "`:293-295` (`token_usage`"),
    ("docs/Audit/agent-13-models.md", "router.py:708", "router.py:896"),
    ("docs/Audit/agent-13-models.md", "`src/paa/models/router.py:127-141` (`ProviderUsage`", "`src/paa/models/router.py:129-143` (`ProviderUsage`"),
    ("docs/Audit/agent-13-models.md", "`models/router.py:127`", "`models/router.py:129`"),
    ("docs/Audit/agent-13-models.md", "`models/router.py:166`", "`models/router.py:167`"),
    # docs/Audit/agent-26-adversarial.md
    ("docs/Audit/agent-26-adversarial.md", "router.py:472-515", "router.py:614-657"),
    ("docs/Audit/agent-26-adversarial.md", "router.py:385-411", "router.py:401-428"),
    ("docs/Audit/agent-26-adversarial.md", "router.py:727-881", "router.py:869-1023"),
    ("docs/Audit/agent-26-adversarial.md", "src/paa/models/router.py:437, 443", "src/paa/models/router.py:504, 510"),
    ("docs/Audit/agent-26-adversarial.md", "router.py:227, 704–723", "router.py:242, 877-896"),
    ("docs/Audit/agent-26-adversarial.md", "router.py:227 + :704–723", "router.py:242 + :877-896"),
    # docs/Audit/agent-19-observability.md
    ("docs/Audit/agent-19-observability.md", "models/router.py:127, 278", "models/router.py:129, 293"),
    # docs/Audit/FINDINGS_REGISTER.md
    ("docs/Audit/FINDINGS_REGISTER.md", "src/paa/models/router.py:127-141", "src/paa/models/router.py:129-143"),
    ("docs/Audit/FINDINGS_REGISTER.md", "router.py:472", "router.py:614"),
    ("docs/Audit/FINDINGS_REGISTER.md", "router.py:517-589", "router.py:696-768"),
    ("docs/Audit/FINDINGS_REGISTER.md", "router.py:708", "router.py:896"),
    ("docs/Audit/FINDINGS_REGISTER.md", "router.py:166", "router.py:167"),
    ("docs/Audit/FINDINGS_REGISTER.md", "models/router.py:127", "models/router.py:129"),
    ("docs/Audit/FINDINGS_REGISTER.md", "models/router.py:166", "models/router.py:167"),
]


def apply(doc: str, old: str, new: str) -> None:
    path = ROOT / doc
    text = path.read_text()
    count = text.count(old)
    if count == 0:
        print(f"MISS: {doc} {old!r}")
        return
    path.write_text(text.replace(old, new))
    print(f"FIXED x{count}: {doc} {old} -> {new}")


for doc, old, new in FIXES:
    apply(doc, old, new)
