# W38 evidence: Directory-confined Unix socket wildcards and WebTransport-over-HTTP/3 sessions

Spec 0.32.0 (D220–D221). Branch `w38`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with full 47-step verification.

## What changed

- **Directory-confined Unix domain socket wildcard grants** (`SGO-NET-002` v7, `SGO-NET-003` v5, D220):
  - Admitted `grant listen unix:DIR/*`, `grant connect unix:DIR/*`, `grant listen unix:@runtime/*` (canonical `unix:@runtime/APP/*`), and `grant connect unix:@runtime/*` in `src/cmd/sgo/iogrant.go`, `src/cmd/link/internal/ld/sgoid.go`, `src/runtime/sgo_iogrant.go`, and `src/runtime/sgo_netdial.go`.
  - Enforced strict single-component confinement: `DIR` must be clean and non-empty (rejecting `unix:*`, `unix:/*`, `//`, `.`, `..`, `*`, and trailing `/`); concrete socket names must be a single non-empty component containing no `/`, `*`, or NUL, never `.` or `..`, and within the 103-byte `sun_path` bound.
  - Extended `root.Dialer(endpoints)` subsumption attenuation so `unix:DIR/*` and `unix:@runtime/*` narrow to the same wildcard or single-component concrete sockets inside `DIR` without ever widening authority or escaping directories.
- **WebTransport-over-HTTP/3 session multiplexing** (`SGO-STD-041` v2, D221):
  - Added `WebTransportSession` (`SessionID`, `OpenStream`, `AcceptStream`, `OpenUniStream`, `AcceptUniStream`, `SendDatagram`, `ReceiveDatagram`, `Close`), `(*ResponseWriter).AcceptWebTransport()`, `(ClientConn).OpenWebTransport(...)`, `FrameWebTransportBidi` (`0x41`), `StreamTypeWebTransportUni` (`0x54`), `SettingEnableWebTransport` (`0x2b603742`), `SettingWebTransportMaxSessions` (`0xc671706a`), `CapsuleCloseWebTransportSession` (`0x2843`), and `ServerConfig`/`ClientConfig` `EnableWebTransport`/`WebTransportMaxSessions` in `src/sgostd/net/http3/`.
  - Routed `0x41` bidirectional streams, `0x54` unidirectional streams, and RFC 9297 Quarter Stream ID datagrams through a single-task `wtHub` actor inside the connection nursery (with optimistic buffering for streams/datagrams arriving concurrently with the `200 OK` handshake), preserving full structured concurrency and zero shared mutable state.
- **External QUIC/HTTP/3 interop hardening** (D221):
  - Tolerated RFC 9204 section 4.3.1 QPACK encoder `0x20` (`Set Dynamic Table Capacity = 0`) instructions in `src/sgostd/net/http3/server.sgo`.
  - Fixed cookie-less RFC 8446 HelloRetryRequest handling in `src/sgostd/crypto/tls/quic.sgo`.
  - Adopted 0-byte server SCIDs on the first decrypted Initial packet in `src/sgostd/net/quic/conn.sgo`.
- **Tests & fixtures**:
  - Runtime unit tests in `src/runtime/sgo_iogrant_test.go` (`TestSGoGrantPatterns` Unix wildcard parsing, subsumption, matching, and escape rejection).
  - 5 new conformance fixtures: `net-unix-wildcard`, `lab-net-unix-wildcard` (8-seed deterministic lab sweep), `net-unix-wildcard-bad` (`SGO_E_USAGE`), `net-unix-wildcard-escape` (`MissingCapability`), and `std-http3-webtransport` (8-seed deterministic lab sweep).
  - `src/sgostd/net/http3/http3_test.sgo` (`TestWebTransportSettingsAndCapsule`).
  - Live Go `net.Dial("unix", ...)` interop against dynamic `unix:DIR/*` sockets in `sgo/scripts/test-udp.py`, and live UDP WebTransport bidi/uni/datagram + capsule close tests in `sgo/scripts/test-quic-h3.py`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/runtime-lane.sh` | `TestSGoGrantPatterns`, `TestSGoNetUnix`, and full runtime suite pass |
| `sgo/scripts/test-std.py` | 41 packages, 106 tests passed (`http3` 4/4 incl. `TestWebTransportSettingsAndCapsule`) |
| `sgo/scripts/conformance.py run` | 847 passed, 0 failed of 847 (incl. all 5 W38 fixtures + 8-seed deterministic lab sweeps) |
| `sgo/scripts/test-udp.py` | UDP IPv4/IPv6 + live Go `net.Dial("unix", ...)` against dynamic `unix:DIR/*` multi-socket server: pass |
| `sgo/scripts/test-quic-h3.py` | QUIC v1 + HTTP/3 + live UDP WebTransport bidi/uni/datagram multiplexing and capsule close: pass |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 47 gate steps pass |
