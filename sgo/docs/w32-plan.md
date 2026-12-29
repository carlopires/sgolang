# W32 plan: `std/encoding/json` (D207, SGO-STD-037, spec 0.27.0)

Reflection-free RFC 8259 JSON parsing, canonical serialization, validation, and formatting in pure
S-Go (`check` error propagation, zero package state, zero capabilities), built and verified on the
warm `linux/amd64` EC2 spot host (`sgo/scripts/ec2.sh`).

## Step 1: Implement `src/sgostd/encoding/json/`

- `scanner.sgo`: RFC 8259 byte-by-byte state machine ported from Go's `encoding/json/scanner.go`
  and `indent.go` (max nesting depth 10,000, `SyntaxError{Msg, Offset}`, `Valid`, `Compact`,
  `Indent`, `HTMLEscape`).
- `json.sgo`: `Kind`, `Value`, constructors (`NullValue`, `BoolValue`, `IntValue`, `FloatValue`,
  `NumberValue`, `StringValue`, `ArrayValue`, `ObjectValue`), accessors (`Kind`, `IsNull`, `Bool`,
  `Int`, `Float`, `Number`, `Str`, `Array`, `Object`, `Len`, `Index`, `Get`, `Keys`), `Parse`,
  `ParseString`, `Marshal`, `MarshalString`, `MarshalIndent`, `QuoteString`.
- `json_test.sgo`: unit tests covering exact 64-bit integer preservation, surrogate pairs, invalid
  UTF-8, deep nesting limit, non-finite floats, duplicate keys, round-trips, and formatting.

## Step 2: Differential test suite against Go's `encoding/json`

- `sgo/scripts/test-std-json.py`: compares `Valid`, `Compact`, `Indent`, `HTMLEscape`, `Parse`,
  `Marshal`, `MarshalIndent`, and `SyntaxError` offset/messages against Go's `encoding/json` on
  edge cases, RFC 8259 corner cases, Unicode/surrogates/invalid UTF-8, numbers/floats, hostile
  inputs, and seeded random JSON documents.
- Wire into `.github/workflows/sgo-w00.yml`.

## Step 3: Conformance fixtures, spec `0.27.0` freeze, EC2 gate, and merge

- Add conformance fixture `std-json` (positive + negative cases).
- Add `SGO-STD-037` in `sgo/spec/SPEC-STD.md`, bump `sgo/spec/VERSION` to `0.27.0`, update
  `CHANGELOG.md`, `SGO_SPEC_ADMISSION.json`, `TARGET_TCB.json`, compiler/driver identities,
  `inventory.md`, `policy.md`, `GUARANTEES.json`/`GUARANTEES.md`, `MANIFEST`, `sgo.mod`/`sgo.sum`,
  `README.md`, `sgo/README.md`, `SGO_TASKS.json`, and `sgo/evidence/w32/README.md`.
- Verify end-to-end on the warm EC2 spot host (`sgo/scripts/ec2.sh gate`), merge `w32` into `main`,
  and push.
