# W38 plan — Directory-confined Unix socket grants & WebTransport-over-HTTP/3 (spec 0.32.0)

Decisions: D220, D221. Branch: `w38`.

## Goals

Close the final two `sgolang` gaps for a full 1:1 S-Go implementation of `unweb` (`unweb-server` + `unweb` CLI), keeping strict structured concurrency (`nursery`), clean `check` propagation, and deterministic `sgo lab` replay:

1. **Directory-confined Unix domain socket wildcards (`SGO-NET-002` v7, `SGO-NET-003` v5, D220):**
   - Admit `grant listen unix:DIR/*`, `grant connect unix:DIR/*`, `grant listen unix:@runtime/*`, and `grant connect unix:@runtime/*` across driver (`src/cmd/sgo/iogrant.go`), linker (`src/cmd/link/internal/ld/sgoid.go`), and runtime (`src/runtime/sgo_iogrant.go`, `sgo_netdial.go`, `sgo_netfake.go`).
   - Enforce single-component confinement (rejecting `/`, `.`, `..`, `*`, NUL, and malformed wildcard forms like `unix:*`, `unix:/*`, `unix:/a/*/b`, `unix:/a*`) and strict `Dialer` subsumption attenuation.

2. **WebTransport-over-HTTP/3 sessions & external QUIC/H3 interop (`SGO-STD-041` v2, D221):**
   - Advertise `SettingEnableWebTransport` (`0x2b603742`) and `SettingWebTransportMaxSessions` (`0xc671706a`) alongside `SettingEnableConnectProtocol` and `SettingH3Datagram`.
   - Demux incoming WebTransport bidirectional streams (`0x41` + `sessionID`), unidirectional streams (`0x54` + `sessionID`), and RFC 9297 HTTP/3 datagrams (`quarterStreamID`) through a single-task `wtHub` actor inside the connection nursery.
   - Expose shareable `WebTransportSession`, `(*ResponseWriter).AcceptWebTransport()`, and `(ClientConn).OpenWebTransport(...)`, plus `CLOSE_WEBTRANSPORT_SESSION` capsule (`0x2843`), QPACK `0x20` tolerance, cookie-less QUIC-TLS HRR, and 0-byte server SCID adoption.

3. **Verification:**
   - Runtime unit tests (`TestSGoGrantPatterns`, `TestSGoNetUnix`), `std/net/http3` unit tests, 5 new conformance fixtures (`net-unix-wildcard`, `lab-net-unix-wildcard`, `net-unix-wildcard-bad`, `net-unix-wildcard-escape`, `std-http3-webtransport`), live Go Unix socket interop + live UDP WebTransport suite (`test-udp.py`, `test-quic-h3.py`), and full EC2 spot gate + warm AMI refresh.
