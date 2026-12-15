# PAA Chat GUI Explorations

Eight independently art-directed visual directions for a future PAA web chat host. Open **index.html** directly in a browser; no build tooling or dependencies are required.

## Concepts

1. **Aether** — premium glassmorphism, aurora lighting, quiet depth.
2. **Sentinel** — operations console, stronger status hierarchy and denser context.
3. **Daybreak** — warm light surfaces and approachable everyday use.
4. **Terminal** — developer-native, monospaced and keyboard-oriented.
5. **Mosaic** — modular composition and differentiated work zones.
6. **Orbit** — immersive spatial atmosphere with a restrained focal point.
7. **Atelier** — editorial typography, tactile paper surfaces and deliberate spacing.
8. **Prism** — expressive neon glass and chromatic edge lighting.

Use the selector above the preview to switch concepts. The composer, suggestion prompts, navigation feedback, reset control, and motion toggle are interactive. The demo deliberately labels itself as disconnected from the backend.

## Product and architecture boundary

The repository currently exposes a FastAPI ingestion/task/memory API and a ChatService used by the TUI/CLI; the inspected API does **not** expose HTTP chat-session/turn routes. Therefore this gallery is a visual prototype and does not fake a live chat integration.

A production GUI should use a dedicated, explicitly scoped chat-host/API surface around paa.chat.service.ChatService, preserving:
- session identity as a ledger lineage;
- chat turn recording and content storage boundaries;
- runtime-granted capabilities and policy decisions;
- approval gates and clear permission explanations;
- ledger-backed status, task lineage, and evidence;
- loopback-only service posture unless the security model is deliberately revised.

Do not infer authority from UI state. The UI can request and display actions; the runtime remains the authority.

## Design guardrails

- Conversation is the primary work surface; operational context is secondary and collapses on small screens.
- Status uses labels and text, not colour alone.
- Motion is short, interruptible, and removed under reduced-motion preferences or the preview toggle.
- No invented metrics or implied live runtime connection.
- Preserve visible recovery paths for errors, pending work, and approvals in a production implementation.

## Running

Open index.html in a modern browser. Google Fonts are optional; system fallbacks are provided. No network request is made by the demo interaction.
