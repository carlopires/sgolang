# W40 evidence: Service ergonomics stdlib batch (`std/uuid`, `std/cli`, `json`, `strconv`, `strings`)

Spec 0.34.0 (D223–D226). Branch `w40`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with full 47-step verification.

## What changed

- **Pure-S-Go `std/uuid` (`SGO-STD-043`, D223):**
  - RFC 9562 `UUID` (`[16]byte`, comparable shareable value type), `Nil`/`Max`, `NamespaceDNS`/`URL`/`OID`/`X500`, `FromBytes`, `Parse`, `String`, `Bytes`, `IsNil`, `Version`, `Variant`, `TimeMs`.
  - Capability-explicit `NewV4(ent)`, pure SHA-1 `NewV5(namespace, name)`, stateless `NewV7(wc, ent)`, and nursery-owned RFC 9562 §6.2 monotonic `StartV7(n, wc, ent)` / shareable `V7Generator.Next()`.
- **Promoted `std/cli` (`SGO-STD-044`, D224):**
  - Promoted `sgo/examples/cli/cli` into `src/sgostd/cli/` and migrated `sgo/examples/cli` to import `"std/cli"`.
  - Added `Command.PersistentFlags` (inherited across descendant subcommands before and after subcommand words, rendered under `Global Flags:`) and `(*Call).ArgIndex(name string) int` for S-Go argument-path capabilities (`root.ArgDir`, `root.OpenArg`, `root.CreateArg`).
- **Typed `std/encoding/json` field accessors (`SGO-STD-037` v2, D225):**
  - Added `GetString`, `GetInt`, `GetFloat`, `GetBool`, `GetArray`, `GetObject`, `OptString`, `OptInt`, and `OptBool` on `json.Value`.
- **`std/strconv` uint64 + `std/strings` character-set search (`SGO-STD-004` v3, `SGO-STD-002` v2, D226):**
  - Added `strconv.FormatUint` and `strconv.ParseUint` and `strings.IndexAny` and `strings.LastIndexAny`, differentially tested against Go in `sgo/scripts/test-std-diff.py`.
  - Simplified `src/sgostd/log/slog/format.sgo` and `attr.sgo` to use them directly.
- **Tests & conformance fixtures:**
  - Package tests in `uuid`, `cli`, `encoding/json`, `strconv`, and `strings`.
  - Conformance fixtures `std-uuid-basic`, 8-seed deterministic `lab-std-uuid`, and `std-cli-basic` (exercising `PersistentFlags` + `ArgIndex` + `root.OpenArg`).

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/std-api-check.py` | 44 packages, 1,154 exported declarations match `SPEC-STD.md` exactly |
| `sgo/scripts/test-std.py` | 44 packages, 120 tests passed (`uuid` 2/2, `cli` 6/6, `encoding/json` 3/3, `strconv` 5/5, `strings` 4/4, `log/slog` 4/4) |
| `sgo/scripts/test-std-diff.py` | 13,747 checks identical to Go (incl. `FormatUint`, `ParseUint`, `IndexAny`, `LastIndexAny`) |
| `sgo/scripts/test-examples.py` | All examples pass (`sgo/examples/cli` on `std/cli` incl. 64-seed lab sweep) |
| `sgo/scripts/conformance.py run` | 852 passed, 0 failed of 852 (incl. `std-uuid-basic`, 8-seed `lab-std-uuid`, `std-cli-basic`) |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 47 gate steps pass |
