"""INV-10 F-4 (T-311): the TUI's ``runtime.log`` rotates instead of growing unbounded.

The redirect in ``paa.cli.chat`` was a plain append-open — a daemon-lived
chat session grew the file without bound. The fix is the rotating facade
(``_RotatingRuntimeLog``): a file-like object over a
``RotatingFileHandler`` that both halves of the logging stack (structlog's
``PrintLoggerFactory`` and stdlib's ``StreamHandler``) can take as their
stream, with the rollover check riding every write.

These pins drive the facade directly with small bounds, so the rotation is
observed in seconds: the roll happens at the bound, the backup count caps
the history, and bytes written to the stream land in the file exactly as
written (no doubled newlines from a second terminator).
"""

from __future__ import annotations

from pathlib import Path

from paa.cli.chat import (
    _RUNTIME_LOG_BACKUP_COUNT,
    _RUNTIME_LOG_MAX_BYTES,
    _redirect_runtime_logs_to_file,
    _RotatingRuntimeLog,
)


class TestRotatingFacade:
    def test_the_log_rolls_at_the_bound_and_keeps_only_capped_backups(
        self, tmp_path: Path
    ) -> None:
        """The unbounded-growth fail-first: with a 256-byte bound and two
        backups, thirty 80-byte lines must leave exactly three files (the
        current log plus two rolled backups) — never thirty files' worth
        of accumulated bytes, and never a third backup."""
        log = _RotatingRuntimeLog(
            tmp_path / "runtime.log", max_bytes=256, backup_count=2
        )
        try:
            for index in range(30):
                log.write(f"line-{index:03d} " + "x" * 64 + "\n")
            log.flush()
        finally:
            log.close()

        rolled = sorted(p.name for p in tmp_path.glob("runtime.log*"))
        assert rolled == ["runtime.log", "runtime.log.1", "runtime.log.2"]
        # Every file honours the bound (the handler's documented slop is at
        # most one record past it).
        for name in rolled:
            assert (tmp_path / name).stat().st_size <= 256 + 80
        # The current log is the tail of the history, and it is ordered.
        current = (tmp_path / "runtime.log").read_text(encoding="utf-8").splitlines()
        assert current, "the current log is never empty right after a write"
        assert current[-1].startswith("line-"), "the newest line is in the live file"

    def test_bytes_written_land_exactly(self, tmp_path: Path) -> None:
        """The facade must not double-space: the handler's terminator is
        emptied and the writers' own newlines are the only ones — a line
        written through the stream appears verbatim in the file."""
        log = _RotatingRuntimeLog(
            tmp_path / "runtime.log", max_bytes=_RUNTIME_LOG_MAX_BYTES,
            backup_count=_RUNTIME_LOG_BACKUP_COUNT,
        )
        try:
            log.write("one line\n")
            log.flush()
        finally:
            log.close()

        assert (tmp_path / "runtime.log").read_text(encoding="utf-8") == "one line\n"

    def test_the_facade_is_not_a_tty(self, tmp_path: Path) -> None:
        """The colour decision consults ``isatty`` on the stream it is
        handed; a rotating file must answer the same ``False`` the raw file
        object did, or the console renderer would paint colour codes into
        the log."""
        log = _RotatingRuntimeLog(
            tmp_path / "runtime.log", max_bytes=1024, backup_count=1
        )
        try:
            assert log.isatty() is False
        finally:
            log.close()


class TestRedirectWiring:
    def test_the_redirect_installs_the_rotating_facade(self, tmp_path: Path) -> None:
        """The single open point now produces the rotating facade pointed at
        ``PAA_HOME/logs/runtime.log`` — the module-level handle the process
        keeps alive — and writes flow through it to the file."""
        import paa.cli.chat as chat
        from paa.observability.logging import configure_logging

        _redirect_runtime_logs_to_file(tmp_path)
        try:
            handle = chat._log_handle
            assert isinstance(handle, _RotatingRuntimeLog)
            handle.write("wired\n")
            handle.flush()
            assert (tmp_path / "logs" / "runtime.log").read_text(
                encoding="utf-8"
            ) == "wired\n"
        finally:
            if isinstance(handle, _RotatingRuntimeLog):
                handle.close()
            chat._log_handle = None
            configure_logging()  # restore the suite's default stderr stream
