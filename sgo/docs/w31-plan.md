# W31 plan: Runtime I/O foundations (`PeerAddr`, `Rename`, `Sync`) and `std/net/netip`, `std/time` RFC 3339, `std/net/url` (D204–D206)

First wave of server/network infrastructure enabling production servers (such as `unweb`) in S-Go,
keeping the TCB minimal and writing all `std/` code as pure S-Go with `check`.

## Step 1: Runtime I/O additions (D204, D205)

- **`(*sgo.Conn).PeerAddr() (string, error)`** (SGO-NET-002 v5):
  - Production: `getpeername` on darwin/arm64 (libc trampoline), linux/amd64 (`SYS_getpeername=52`),
    linux/arm64 (`SYS_getpeername=205`). Unwraps IPv4-mapped IPv6 to IPv4; formats canonical
    `IP:PORT` via `sgoFormatAddr`. Returns `Unsupported` on Unix sockets.
  - Lab: client end returns dialed `IP:PORT`; server accepted end returns deterministic loopback
    `127.0.0.1:<port>` or `[::1]:<port>` (monotonic ephemeral port starting at 49152 per run);
    `Unsupported` on Unix.
- **`(*sgo.Dir).Rename(oldpath, newpath string) error`** (SGO-FILE-002 v6):
  - Production: `renameat` on darwin/arm64 (libc trampoline), linux/amd64 (`SYS_renameat=264`),
    linux/arm64 (`SYS_renameat=38`). Confined parent resolution via `sgoDirParent` on both paths,
    re-verified after `renameat` with `sgoDirParentStill` (`PathRaced` on race). Refuses
    `ReadOnly` dirs.
  - Lab: atomic entry move in `sgoFakeNode` tree with POSIX error mapping (`NotFound`,
    `IsDirectory`, `NotDirectory`, `NotEmpty`, `PathRejected` on empty or cycle).
- **`(*sgo.Dir).Sync() error` and `(*sgo.File).Sync() error`** (SGO-FILE-002 v6, SGO-FILE-003 v4):
  - Production: `fsync` on darwin/arm64 (libc trampoline), linux/amd64 (`SYS_fsync=74`),
    linux/arm64 (`SYS_fsync=82`).
  - Lab: choice point returning `nil` (or `Cancelled`).
- Regenerate `TARGET_TCB.json` and compiler/driver `tcbtable.go` via `tcb-manifest.py --write`,
  rebuild stage-0 toolchain (`build-stage0.sh`), add runtime tests and conformance fixtures.

## Step 2: `std/net/netip` (D206, SGO-STD-035)

- Value types `Addr`, `AddrPort`, `Prefix` (comparable, shareable, map keys).
- `ParseAddr`, `ParseAddrPort`, `ParsePrefix`, `AddrFrom4`, `AddrFrom16`, `AddrFromSlice`,
  `AddrPortFrom`, `PrefixFrom`, `IPv4Unspecified`, `IPv6Unspecified`, `IPv6Loopback`, and Go's
  methods (`Port() int`, `Bits() int`).
- Wire `std/net/http` onto `std/net/netip` (replacing duplicate `src/sgostd/net/http/netip.sgo`).
- Differential test `sgo/scripts/test-std-netip.py` against Go's `net/netip`.

## Step 3: `std/time` UTC / RFC 3339 (D206, SGO-STD-010 v2)

- Pure UTC calendar math (Howard Hinnant / civil-from-days algorithm, exact 64-bit `int` range)
  with zero ambient clock:
  - `FormatRFC3339(unixSec int) string`, `FormatRFC3339Millis(unixMs int) string`
  - `ParseRFC3339(s string) (int, error)`, `ParseRFC3339Millis(s string) (int, error)`
  - `UnixDate(unixSec int) (int, int, int, int, int, int, int)`, `DateUnix(year, month, day, hour, min, sec int) int`
- Differential test against Go's `time` package.

## Step 4: `std/net/url` (D206, SGO-STD-036)

- `URL`, `Userinfo`, `Values`, `Parse`, `ParseRequestURI`, `ParseQuery`, `QueryEscape`,
  `QueryUnescape`, `PathEscape`, `PathUnescape`, `User`, `UserPassword`, and Go's methods.
- Differential test `sgo/scripts/test-std-url.py` against Go's `net/url`.

## Step 5: Spec freeze `0.26.0`, verification, and evidence

- Conformance fixtures (production + lab), CI workflow wiring, `spec-tool.py update`,
  `std-manifest.py --write`, `std-api-check.py`, `guarantee-check.py`, `license-audit.py`,
  `sgo/evidence/w31/README.md`, and merge to `main`.
