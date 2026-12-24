# #208: [P2] paa acp opencode refuses the installed OpenCode (v2.4.4) against the pinned ACP adapter (==1.19.6)

Labels: bug, priority: medium, area: agents, ux

_Found by a black-box terminal campaign on paa 4.2.0 (2026-12-23), from the user side. No repository test suite was used as evidence._

## Summary
`paa acp opencode` refuses any currently installed OpenCode: the verified ACP adapter is pinned to `==1.19.6` and the installed CLI is v2.4.4. The attach route cannot be exercised without installing an old version, and the pinned version is not documented in `--help`.

## Repro
```
paa acp opencode --prompt "Create a file named acp-marker.txt containing 'acp works' in the workspace root." --workspace ws --pass-env OPENROUTER_API_KEY --timeout 180
```

## Observed
```
opencode ACP refused: installed OpenCode version does not match the verified ACP
adapter (actual='opencode v2.4.4\n\\n', expected='==1.19.6')
```
exit code 2. (Note the `actual` value carries a literal `\n\n`, which suggests the version string is not stripped before comparison.)

## Expected
Either the adapter accepts the current OpenCode, or the refusal is a documented setup step ("install opencode 1.19.6" / a wrapper), or `--help` states the verified version range.

## Impact
The ACP attach route is unusable with a normal, current OpenCode install. The refusal itself is honest and names both versions - keep that - but there is no remedy in the message beyond downgrading, which nothing says.

## Environment
paa 4.2.0, Linux, opencode v2.4.4 (snap), docker sandbox (NAMESPACE).

