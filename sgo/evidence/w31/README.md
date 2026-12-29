# W31 evidence: Runtime I/O foundations (`PeerAddr`, `Rename`, `Sync`) and `std/net/netip`, `std/time` RFC 3339, `std/net/url`

Spec 0.26.0 (D204–D206). Branch `w31`; state: verified locally on darwin/arm64 (cross-compile checked for darwin/arm64, linux/amd64, linux/arm64; Linux CI at the W31 merge).

## What changed

- **`(*sgo.Conn).PeerAddr() (string, error)`** (SGO-NET-002 v5, D204):
  - Production: `getpeername` on darwin/arm64 (libc trampoline), linux/amd64 (`SYS_getpeername=52`), and linux/arm64 (`SYS_getpeername=205`), unwrapping IPv4-mapped IPv6 to IPv4 and formatting canonical `IP:PORT`; returns `Unsupported` on Unix sockets.
  - Lab: returns dialed `IP:PORT` on client ends and deterministic loopback `127.0.0.1:<port>` / `[::1]:<port>` (monotonic ephemeral port starting at 49152 per run) on accepted server ends; `Unsupported` on Unix.
- **`(*sgo.Dir).Rename`, `(*sgo.Dir).Sync`, `(*sgo.File).Sync`** (SGO-FILE-002 v6, SGO-FILE-003 v4, D205):
  - Production: confined parent resolution on both rename paths, `renameat` + parent re-verification (`PathRaced` on concurrent rename race, refused with `MissingCapability` on read-only handles), and `fsync` on both files and directories across darwin/arm64, linux/amd64, and linux/arm64.
  - Lab: atomic entry move in `sgoFakeNode` with POSIX error mapping and cycle rejection (`PathRejected`), plus choice points on `Sync`.
- **`std/net/netip`** (SGO-STD-035, D206): immutable, comparable, shareable `Addr`, `AddrPort`, and `Prefix` value types (valid map keys) matching Go's `net/netip` (`Port() int`, `Bits() int`); `std/net/http` refactored to use `std/net/netip` directly (removing duplicate `src/sgostd/net/http/netip.sgo`).
- **`std/time` UTC / RFC 3339** (SGO-STD-010 v2, D206): pure UTC calendar and strict RFC 3339 functions (`UnixDate`, `DateUnix`, `FormatRFC3339`, `FormatRFC3339Millis`, `ParseRFC3339`, `ParseRFC3339Millis`), zero ambient clock.
- **`std/net/url`** (SGO-STD-036, D206): `URL`, `Userinfo`, `Values`, `Error`, `EscapeError`, `InvalidHostError`, `Parse`, `ParseRequestURI`, `ParseQuery`, `QueryEscape`/`Unescape`, `PathEscape`/`Unescape`, RFC 3986 reference resolution, and RFC 6874 IPv6 zone validation via `std/net/netip`.
- **Compiler fix (`ConvExpr.SGoChecked`)**: marked user-written conversions in unified IR so compiler-synthesized conversions from `walk` (such as Go 1.27's dense-switch lookup-table lowering `uint(int(c) - minVal)`) do not trigger S-Go's runtime checked conversion guard (`fixture:val-switch-byte-lookup`).

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std.py` | 36 std packages, 83 tests passed |
| `sgo/scripts/test-std-netip.py` | 8,349 differential checks per seed (seeds 1 and 7) against Go `net/netip`: 0 differ |
| `sgo/scripts/test-std-url.py` | 441 differential checks per seed (seeds 1 and 7) against Go `net/url` (incl. RFC 3986 §5.4): 0 differ |
| `sgo/scripts/test-std-diff.py` | 12,091 differential checks per seed (seeds 1 and 7), including `std/time` UTC / RFC 3339 against Go `time`: 0 differ |
| `sgo/scripts/test-std-http.py` | 97 cases read, 44 written and read back (with `std/net/http` wired onto `std/net/netip`): 0 differ |
| `sgo/scripts/test-http-live.py` | S-Go client vs Go server (11 lines), `examples/https` vs Go server (2 lines), Go client vs S-Go server (15 lines): ok |
| `sgo/scripts/test-examples.py` | all 7 examples (`pipeline`, `service`, `replay`, `happyeyeballs`, `httpserver`, `cli`, `https`) check, test, run, lab sweep: ok |
| `sgo/scripts/runtime-lane.sh` | `TestSGo*` and `TestAPI*` (`runtime` + `sgo`) and `-race` lane pass (`TestSGoDirRenameAndSync` incl. `PathRaced` hook, `TestSGoNet` incl. `PeerAddr`) |
| `sgo/scripts/conformance.py run` | 823 passed, 0 failed of 823 (incl. 9 new W31 fixtures: `net-peeraddr`, `lab-net-peeraddr`, `file-rename-sync`, `lab-file-rename-sync`, `file-rename-readonly`, `std-netip`, `std-time-rfc3339`, `std-url`, `val-switch-byte-lookup`) |
| Cross-compile targets | `darwin/arm64`, `linux/amd64`, `linux/arm64` build cleanly |
| Spec, TCB, API, policy, license, lowering, trust gates | `spec-tool.py`, `std-api-check.py` (36 packages, 721 declarations), `std-manifest.py` (97 entries), `tcb-manifest.py`, `inventory-check.py`, `policy-report.py`, `guarantee-check.py`, `license-audit.py`, `lock-alloc-check.py`, `legacy-audit.py`, `test-negative.py`, `test-mutations.py`, `test-flags.py`, `test-tcb.py`, `test-identity.py`, `test-modules.py`, `test-lab.py`, `test-x10.py`, `test-cli.py`, `test-native-lowering.py`, `test-map-lowering.py`, `sgoadmit`/`ld` trust tests all pass |

Found by the checks and fixed before the freeze: Go 1.27's `walk/switch.go` lookup-table lowering synthesized `OCONV(TINT -> TUINT)` with the switch's `.sgo` source position, which `ssagen` checked as a user conversion when `c < minVal` (caught by `test-std-url.py` on `shouldEscape` fragment characters); fixed by tracking `ConvExpr.SGoChecked` through unified IR like `BinaryExpr.SGoChecked` and covered by `fixture:val-switch-byte-lookup`.
