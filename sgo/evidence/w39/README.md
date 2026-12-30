# W39 evidence: Structured JSON and logfmt logging (`std/log/slog`)

Spec 0.33.0 (D222). Branch `w39`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with full 47-step verification.

## What changed

- **Pure-S-Go `std/log/slog` package** (`SGO-STD-042`, D222):
  - Typed `Attr` constructors (`String`, `Int`, `Uint64`, `Float64`, `Bool`, `Strings`, `Err`) passed via explicit `[]Attr` slices without reflection or variadics; empty-key attributes and `Err(nil)` are skipped cleanly.
  - Severity levels (`LevelDebug`, `LevelInfo`, `LevelWarn`, `LevelError`), `LevelString`, and `ParseLevel`.
  - Single-pass RFC 8259 JSON (`FormatJSON`) and logfmt (`FormatText`) formatting (`FormatRecord`) supporting `TimeRFC3339`, `TimeRFC3339Millis`, `TimeUnix`, `TimeUnixMs`, `TimeNone`, and configurable `TimeKey`, `LevelKey`, and `MessageKey`.
  - Shareable nursery-owned actor `Logger` handles (`Start`, `StartNoClock`, `StartFile`, `StartChan`, `StartChanNoClock`) embeddable in structs and shareable across tasks without `sgo.Copy`, featuring immutable pre-encoded `With`, synchronous `Flush`, safe zero-value no-op behavior, and deferred drain-on-cancel so final shutdown entries are preserved.
  - Task-local `SyncLogger` (`New`, `Enabled`, `With`, `Log`, `LogAt`, `Debug`, `Info`, `Warn`, `Error`) writing directly to any `io.Writer` without requiring a nursery.
- **Tests & conformance fixtures**:
  - `src/sgostd/log/slog/slog_test.sgo` (`TestLevelsAndParse`, `TestFormatJSONAndText`, `TestSyncLoggerAndWith`, `TestConcurrentActorLoggerAndDrain`).
  - `sgo/testdata/conformance/std-slog-basic` (stdout actor, `SyncLogger`, `StartFile` + `WallClock`).
  - `sgo/testdata/conformance/lab-std-slog` (8-seed deterministic `sgo lab` sweep verifying virtual `WallClock`, concurrent `With` child loggers, `Flush`, and drain-on-cancel).

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/std-api-check.py` | 42 packages match `SPEC-STD.md` exactly |
| `sgo/scripts/test-std.py` | 42 packages, 110 tests passed (`log/slog` 4/4) |
| `sgo/scripts/conformance.py run` | 849 passed, 0 failed of 849 (incl. `std-slog-basic` and 8-seed `lab-std-slog`) |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 47 gate steps pass |
