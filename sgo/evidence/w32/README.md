# W32 evidence: Reflection-free `std/encoding/json`

Spec 0.27.0 (D207). Branch `w32`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with cross-compile checks for `darwin/arm64`, `linux/amd64`, and `linux/arm64`.

## What changed

- **`std/encoding/json`** (SGO-STD-037, D207): pure S-Go reflection-free RFC 8259 JSON package:
  - `src/sgostd/encoding/json/scanner.sgo`: state-machine scanner ported from Go 1.27's `src/encoding/json/scanner.go` (integer state constants, zero function fields, `maxNestingDepth = 10000`), shareable value-receiver `SyntaxError{Msg, Offset}`, `Valid`, `Compact`, `Indent`, `HTMLEscape`.
  - `src/sgostd/encoding/json/json.sgo`: `Kind` (`Null`, `Bool`, `Number`, `String`, `Array`, `Object` + `String()`), `Value` (zero value is JSON `null`; raw decimal number storage preserves exact 64-bit `int` values without `float64` loss), constructors (`NullValue`, `BoolValue`, `IntValue`, `FloatValue`, `NumberValue`, `StringValue`, `ArrayValue`, `ObjectValue`), accessors (`Kind`, `IsNull`, `Bool`, `Int`, `Float`, `Number`, `Str`, `Array`, `Object`, `Len`, `Index`, `Get`, `Keys`), iterative `Parse` / `ParseString` (UTF-16 surrogate pair decoding, invalid UTF-8 coercion to U+FFFD, duplicate keys last-wins), canonical sorted-key HTML-safe `Marshal` / `MarshalString` / `MarshalIndent`, and `QuoteString`.
  - `src/sgostd/encoding/json/json_test.sgo`: unit tests covering 64-bit `MaxInt`/`MinInt`, surrogate pairs, `NaN`/`+Inf`/`-Inf` rejection, duplicate keys, depth > 10,000, `Compact`/`Indent`/`HTMLEscape`, and round-trips.
  - `sgo/testdata/conformance/std-json/`: conformance fixture covering `SGO-STD-037`.
  - `sgo/scripts/test-std-json.py`: differential harness against Go's `encoding/json`, wired into `.github/workflows/sgo-w00.yml` and `sgo/scripts/ec2.sh`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std.py` | 37 std packages, 85 tests passed |
| `sgo/scripts/test-std-json.py` | 748 differential checks per seed (seeds 1 and 7) against Go `encoding/json`: 0 differ |
| `sgo/scripts/conformance.py run` | 824 passed, 0 failed of 824 (incl. `std-json`) |
| Cross-compile targets | `darwin/arm64`, `linux/amd64`, `linux/arm64` build cleanly |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | `spec-tool`, `inventory-check`, `tcb-manifest`, `std-manifest` (99 entries), `std-api-check` (37 packages, 763 declarations), `generated-twin`, `adoption-check`, `policy-report`, `license-audit`, `guarantee-check`, `lock-alloc`, `res-kind`, `conformance`, `test-std*`, `test-http-live`, `test-examples`, `test-lab`, `test-modules`, `test-flags`, `test-tcb`, `test-identity`, `test-mutations`, `legacy-audit`, `test-negative`, `test-x10`, `test-cli`, `native-lowering`, `map-lowering`, `runtime-lane`, `runtime-race`, `host-trust`, `clean-tree` all pass |
