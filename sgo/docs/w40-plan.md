# W40 Plan — Service Ergonomics Stdlib Batch (`std/uuid`, `std/cli`, `json`, `strconv`, `strings`)

Spec target: **0.34.0** (D223–D226; `SGO-STD-043`, `SGO-STD-044`, `SGO-STD-037` v2, `SGO-STD-004` v3, `SGO-STD-002` v2).

## Goals

Eliminate recurring boilerplate uncovered while building real S-Go services (`unweb-sgo`) and stdlib packages (`std/log/slog`) by standardizing five tightly scoped capabilities in pure S-Go:

1. **`std/uuid` (`SGO-STD-043`, D223):** RFC 9562 UUIDs (`UUID [16]byte`, `Nil`/`Max`, `NamespaceDNS`/`URL`/`OID`/`X500`, `Parse`, `FromBytes`, `NewV4`, `NewV5`, `NewV7`, plus nursery-owned monotonic RFC 9562 §6.2 `StartV7` / `V7Generator`).
2. **`std/cli` (`SGO-STD-044`, D224):** Promote `sgo/examples/cli/cli` into `src/sgostd/cli/` with `Command.PersistentFlags` (inherited before & after subcommands, shown under `Global Flags:`) and `(*Call).ArgIndex(name string) int` for `root.ArgDir`/`root.OpenArg`/`root.CreateArg`, and migrate `sgo/examples/cli` to `"std/cli"`.
3. **`std/encoding/json` typed object accessors (`SGO-STD-037` v2, D225):** `GetString`, `GetInt`, `GetFloat`, `GetBool`, `GetArray`, `GetObject`, `OptString`, `OptInt`, `OptBool` on `json.Value`.
4. **`std/strconv` unsigned 64-bit conversions (`SGO-STD-004` v3, D226):** `FormatUint(u uint64, base int) string` and `ParseUint(s string, base int) (uint64, error)`, simplifying `std/log/slog/format.sgo`.
5. **`std/strings` character-set search (`SGO-STD-002` v2, D226):** UTF-8 rune-aware `IndexAny(s, chars string) int` and `LastIndexAny(s, chars string) int`, simplifying `std/log/slog/attr.sgo`.

## Deliverables

- `src/sgostd/uuid/{uuid.sgo, uuid_test.sgo}`
- `src/sgostd/cli/{cli.sgo, call.sgo, help.sgo, parse.sgo, cli_test.sgo}` + `sgo/examples/cli` updated
- Extensions and unit tests in `src/sgostd/encoding/json`, `src/sgostd/strconv`, `src/sgostd/strings`, plus `test-std-diff.py` differential coverage against Go
- Conformance fixtures: `std-uuid-basic`, `lab-std-uuid` (8-seed deterministic sweep), `std-cli-basic`
- Spec & metadata freeze (`0.34.0`) verified by full 47-step EC2 `linux/amd64` spot gate.
