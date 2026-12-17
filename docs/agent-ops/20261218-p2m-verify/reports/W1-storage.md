# W1-storage — rows 222-241 (20 rows): ALREADY-FIXED, verified live

Subagent W1-STORAGE (worktree `paa-work/wt/storage`, branch `audit/p2m-storage` @ `d33c98d`).
Every row's handling code read live; every covering test run and passing.
Fix commits: `ff05510` (WS-M1 "close 23 MEDIUM findings"), re-applied `0291135`.

| ledger-row | site | live verification | covering test |
|---|---|---|---|
| 222 | artifacts.py archive/retrieve/restore/verify L137/L267/L288/L319 | every blocking CAS call runs via `asyncio.to_thread`; `retrieve_stream`'s sync-iterator caveat documented in the module docstring | test_coldlake.py::test_archive_offloads_the_blocking_cas_copy_to_a_worker_thread, ::test_retrieve_offloads_the_blocking_cas_read_to_a_worker_thread |
| 223 | artifacts.py verify L312-327 | `_digest_of()` resolution inside verify's try; `MalformedRequest` ⊂ `BlobError` ⊂ `StorageError`; damaged `blob_uri` returns False + logs | test_coldlake.py::test_verify_reports_a_damaged_blob_uri_without_raising |
| 224 | cas.py L601-610 | `total_bytes()` catches `FileNotFoundError` before the OSError translation, skips the vanished file | test_coldlake.py::test_total_bytes_tolerates_a_file_vanished_mid_sweep |
| 225 | cas.py L826 | `destination.parent.mkdir` inside `export_to_file`'s try, translated via `raise_blob_error` | test_coldlake.py::test_export_to_file_reports_an_uncreatable_destination_in_the_vocabulary |
| 226 | signals.py L167, L447 | `record()` offloads the CAS put and `payload_bytes()` the CAS get via `asyncio.to_thread` | test_coldlake.py::test_record_offloads_the_cas_put_to_a_worker_thread, ::test_payload_bytes_offloads_the_cas_get_to_a_worker_thread |
| 227 | signals.py L279-294 | claim flip guarded: `UPDATE … WHERE id IN (…) AND sync_status='unprocessed' RETURNING id`, return filtered to won | test_coldlake.py::test_claim_unprocessed_returns_only_the_rows_it_flipped, ::test_claim_unprocessed_is_exclusive |
| 228 | kuzu_backend.py L382-428 | `upsert_edge` identity = (from, to, rel_type, valid_from), `WHERE e.valid_from = $valid_from`, in-place update on match | test_graph.py::test_upsert_edge_keys_on_the_full_four_tuple |
| 229 | kuzu_backend.py | parallel live edges filed with explicit CREATE on fresh valid_from; retraction scoped to the 4-tuple; backends agree | test_graph.py::test_retracting_one_version_leaves_the_parallel_version_live, ::test_backends_return_identical_results |
| 230 | redis_backend.py L268-282 | `_promote_delayed` republishes (xadd) before hdel, only after winning zrem | test_queue.py::test_promotion_republishes_before_it_deletes_the_body |
| 231 | redis_backend.py L375-386 | ack of a delayed message hdels only when its own zrem won; losing the race is a no-op | test_queue.py::test_acking_a_delayed_message_it_loses_is_a_no_op, ::test_acking_a_delayed_message_it_wins_removes_the_body |
| 232 | redis_backend.py L399-400 | ack does xdel before xack; crash leaves a PEL tombstone autoclaim retires | test_queue.py::test_ack_retires_the_stream_entry_before_clearing_the_pend |
| 233 | redis_backend.py L503-520 | `reclaim_expired` continues below-ceiling entries without counting; returns only entries moved | test_queue.py::test_reclaim_expired_counts_only_the_entries_it_moved |
| 234 | sqlite_backend.py L496-506, L545-555 | both lock read sites coerce via `from_iso(row["expires_at"])`; datetime never compared to ISO string | test_queue.py::test_lock_reads_the_server_shaped_timestamp |
| 235 | database.py L551-572 | `_reader()` captures the pool object at checkout, puts back only if `self._read_pool is pool` | test_errors.py::TestTheReadPathIsABoundary::test_a_read_in_flight_survives_a_close_underneath |
| 236 | database.py L2010, L1991, L1956, L1961 | generalized `_rewrite_blobs_failing_json_valid` + four wired first-step pre-repairs (v6 attributes, v5 provenance, v2 raw_payload, queue payload) | test_migrations.py::test_a_v1_database_with_corrupt_json_blobs_is_pre_repaired |
| 237 | postgres.py L812, L835 | `_PostgresMigrationTransport.read`/`._transaction` route through `_raise_driver_error`; non-driver errors keep type/traceback | test_errors.py::TestTheMigrationTransportBoundaryIsNarrow |
| 238 | schema_parser.py L249-260 | unterminated `/*` raises `SchemaParseError` instead of blanking to EOF | test_schema_parser.py::test_an_unterminated_block_comment_is_an_error |
| 239 | schema_postgres.sql L226-229 | trgm indexes target `canonical_name_norm`/`aliases_norm` `gin_trgm_ops` | test_schema_parity.py::test_the_postgres_trgm_indexes_target_the_normalised_columns |
| 240 | numpy_backend.py L143-158 | `NumpyVectorStore.close()` catches flush failure, logs `vector.numpy_close_flush_failed`, swallows | test_vector.py::test_numpy_close_does_not_raise_when_the_flush_fails |
| 241 | store.py L367-384 | `as_unit_vector` accumulates the norm in float64, divides in float64 before the float32 cast | test_vector.py::test_as_unit_vector_survives_a_float32_overflowing_norm, ::test_as_unit_vector_still_refuses_an_underflowing_zero_norm |

Gates: ruff All checks passed!; mypy Success (269 files); tests/storage 692 passed / 246 skipped
(the skips: kuzu-parametrized halves — the graph extra is not installed locally, by design;
the SQLite halves pass); conventions 76 passed. Batch re-run of the 20 rows' covering tests:
27 passed / 2 skipped. Working tree clean — zero production/test changes needed.
