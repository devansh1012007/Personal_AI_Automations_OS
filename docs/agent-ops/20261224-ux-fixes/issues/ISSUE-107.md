# #107: [Performance] Make chat replay and episodic recall scale with session size

Labels: bug, enhancement

## Problem

Two chat paths grow with unrelated or historical data:

1. `ChatService.send()` calls `resume_session()` on every message. `session_record()` reads the entire session lineage and folds it again (`src/paa/chat/service.py`, `src/paa/chat/session.py`). Repeated full replay makes cumulative work quadratic as a long-lived session grows.
2. `ChatLoop._read_episodic()` scans `iter_by_channel(CHAT_CHANNEL, newest_first=True)` without a limit, parses rows in Python, and filters by `session_id` after reading them. A session with only a few relevant turns can scan a large amount of other sessions' history.

This is not noticeable in a tiny demo. It becomes a latency and database-load problem as users keep their sessions and signal history.

## Expected behavior

Use an incremental/session projection or read-from-version approach for session state. Push session filtering into the storage query and add a suitable index for episodic recall. Keep the ledger as source of truth; the optimization must remain replayable and preserve SQLite/PostgreSQL parity.

## Acceptance criteria

- Sending a new turn does not fold the full session history from genesis.
- Episodic recall filters by session in storage and reads only a bounded page/window.
- Pagination has deterministic ordering and handles ties.
- Add scale tests with long sessions and many unrelated chat signals; assert bounded rows read and stable latency growth.
