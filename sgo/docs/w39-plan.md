# W39 Plan — Structured JSON and Logfmt Logging (`std/log/slog`)

Spec target: **0.33.0** (D222, `SGO-STD-042`).

## Goals

Provide a pure-S-Go structured logging package (`std/log/slog`) designed specifically for S-Go's
explicit capability model (`SGO-PROC-003`, `SGO-COMP-002`) and structured concurrency (`SGO-NUR-001`,
`SGO-COMP-004`), eliminating custom logging-actor boilerplate in concurrent services.

## Deliverables

1. `src/sgostd/log/slog/`:
   - `attr.sgo`: severity levels (`LevelDebug`, `LevelInfo`, `LevelWarn`, `LevelError`), `LevelString`, `ParseLevel`, output/time format enums, `Options`, and typed `Attr` constructors (`String`, `Int`, `Uint64`, `Float64`, `Bool`, `Strings`, `Err`).
   - `format.sgo`: single-pass RFC 8259 JSON (`FormatJSON`) and logfmt (`FormatText`) record formatter (`FormatRecord`) with UTF-8/float safety and `std/time` RFC 3339 / Unix timestamps.
   - `slog.sgo`: shareable nursery-owned actor `Logger` (`Start`, `StartNoClock`, `StartFile`, `StartChan`, `StartChanNoClock`, pre-encoded immutable `With`, `Flush`, drain-on-cancel) and task-local `SyncLogger` (`New`, `Log`, `LogAt`, `With`).
   - `slog_test.sgo`: unit tests covering levels, formatting, `SyncLogger`, concurrent actor `Logger`, `With`, `Flush`, and drain-on-cancel.
2. Conformance fixtures:
   - `sgo/testdata/conformance/std-slog-basic/` (`kind: "run"`)
   - `sgo/testdata/conformance/lab-std-slog/` (`kind: "lab"`, 8-seed deterministic sweep)
3. Spec & metadata freeze (`0.33.0`) verified by full EC2 `linux/amd64` spot gate.
