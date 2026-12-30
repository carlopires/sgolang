# W37 evidence: standard library structured-concurrency hardening & `check` modernization audit

Spec 0.31.0 (zero public API or specification changes). Branch `w37`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`).

## Audit summary (all 41 `src/sgostd/` packages)

- **Structured concurrency & task-local isolation:** All 41 packages compile under S-Go's closed user admission rules (`SGO-IMP-004`) with zero hidden goroutines, zero ambient authority, and zero mutable package state. All concurrent stdlib packages (`std/net/http`, `std/net/websocket`, `std/net/quic`, `std/net/http3`) own every child task inside explicit nurseries and pass task-local handlers via `sgo.Copy` over synchronized channels.
- **`check` statement discipline:** Combined with the earlier pre-W31 pass (`53f0a778f8`) and W31–W36 native S-Go implementations (>520 `check` sites), every remaining plain error-propagation site in production stdlib files and test files was audited and converted where semantics preserve exact error/partial-return contracts.

## Changes

- **`std/net/quic`** (`conn.sgo`, `endpoint.sgo`):
  - Flushed queued stream data / FIN frames (`e.flushPackets`) before sending `CONNECTION_CLOSE` in `runLoop`'s `closeCh` arm so closing immediately after `Stream.CloseWrite()` never races ahead of the final FIN packet.
  - Extracted `initClientEngine` and `initServerEngine` helpers using `check` across transport parameter marshaling, `tls.QUICClient`/`QUICServer`, Initial key derivation, and initial TLS event draining, replacing 7 repetitive manual error branches and guaranteeing `doneCh` closure on early init failure.
  - Simplified `parseFrames` error propagation in `onDatagram` to use `check`.
- **`std/net/http3`** (`frame.sgo`, `server.sgo`):
  - Enforced RFC 9114 §6.2.1 critical stream closure: if a peer sends FIN (`io.IsEOF`) on Control, QPACK Encoder, or QPACK Decoder uni-streams while the connection is alive, closes the QUIC connection with `ErrClosedCriticalStream` (`0x104`).
  - Simplified `readFrameHead` to use `check readVarintFrom(r)`.
- **`std/net/http`** (`server.sgo`, `stream.sgo`):
  - Changed per-connection task cleanup in `Serve` and `ServeStream` to `defer func() { _ = c.Close() }()` so connection sockets close immediately on any task exit (normal return, error, cancellation, or panic) rather than waiting for the server nursery to end.
- **Stdlib package tests** (`bufio`, `encoding/base64`, `encoding/hex`, `crypto/chacha20poly1305`, `crypto/cipher`, `crypto/x509`, `net/http`):
  - Replaced `v, err := ...; if err != nil || ...` boilerplate with `v := check ...` so tests are cleaner and surface underlying errors directly.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/std-manifest.py --check` | 123 entries ok |
| `sgo/scripts/std-api-check.py` | 41 packages, 1,012 exported declarations, each specified |
| `sgo/scripts/test-std.py` | 41 packages, 105 tests passed |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 47 gate steps (`GATE-PASS`, 842/842 conformance, live HTTP/WS/TLS/UDP/QUIC/H3, `runtime-lane`, `runtime-race`) pass |
