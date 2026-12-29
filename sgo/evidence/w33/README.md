# W33 evidence: HTTP streaming & `101` hijack, `std/crypto/sha1`, and `std/net/websocket`

Spec 0.28.0 (D208–D210). Branch `w33`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with cross-compile checks for `darwin/arm64`, `linux/amd64`, and `linux/arm64`.

## What changed

- **`std/io`** (`SGO-STD-008` v2, D209): added shareable `EOF() error` sentinel and `IsEOF(err error) bool` matching both runtime `sgo.IsEOF` and `io.EOF()`.
- **`std/crypto/sha1`** (`SGO-STD-038`, D208): pure S-Go FIPS 180-4 SHA-1 (`Size`, `BlockSize`, `New`, `Sum`) with no data-dependent branches or tables, for legacy protocol interoperability (RFC 6455 WebSocket handshakes).
- **`std/net/http`** (`SGO-STD-034` v2, D209):
  - Preserved caller `Connection` headers on `Write` when `!Close` (`Connection: Upgrade`).
  - Added `BodyReader` (incremental `Content-Length`, chunked with 16 KiB overhead and trailer checks, read-to-close, deferred `Expect: 100-continue`), `ChunkedWriter`, `StreamRequest`, `StreamResponse`, `ReadRequestHead`, `ReadResponseHead`.
  - Added server `ResponseWriter` (immediate-flush chunked SSE streaming, `101 Switching Protocols` header writing, `Hijack() (io.ReadWriter, error)` preserving buffered read-ahead bytes), `StreamHandler`, `ServeStream`, `ServeConnStream` (`HandlerTimeoutMs <= 0` for long-lived streams).
  - Added client `(*ClientConn).DoStream` and `(*ClientConn).Hijack`.
- **`std/net/websocket`** (`SGO-STD-039`, D210):
  - Pure S-Go RFC 6455 WebSocket client & server (`Handshake`, `Accept`, `ValidateUpgradeRequest`, `IsUpgradeRequest`, `ComputeAcceptKey`, unified `Conn`, and split full-duplex `Reader` + `NewClientWriter`/`NewServerWriter` for concurrent 2-task `*sgo.Conn` servers/clients inside a `nursery`).
  - Immutable shareable `Message{Type, Data}` and value-receiver `CloseError{Code, Text}`.
  - SHA-256-CTR client per-frame masking seeded from `*sgo.Entropy` at construction (no capability stored in structs, deterministic in `sgo lab`), fragmentation with interleaved control frames, UTF-8/close-code validation, and pre-allocation `MaxMessageBytes` checks.
- **Tests & fixtures**: `std-sha1-basic`, `std-http-stream`, `std-websocket` conformance fixtures; `sgo/scripts/test-std-ws.py` wired into `.github/workflows/sgo-w00.yml` and `sgo/scripts/ec2.sh`; `sha1` added to `sgo/scripts/test-std-crypto.py`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std.py` | 39 std packages, 92 tests passed |
| `sgo/scripts/test-std-ws.py` | `sha1` 1,330 checks/seed (0 differ); live HTTP streaming + `101` hijack + `ws://` + TLS 1.3 `wss://` + 5/5 hostile frames + `ServeStream`/`Accept` + 2-task full-duplex `*sgo.Conn` against Go: ok |
| `sgo/scripts/test-std-http.py` & `test-http-live.py` | 97/97 messages (0 differ); live HTTP/HTTPS client & server: ok |
| `sgo/scripts/conformance.py run` | 827 passed, 0 failed of 827 (incl. `std-sha1-basic`, `std-http-stream`, `std-websocket`) |
| Cross-compile targets | `darwin/arm64`, `linux/amd64`, `linux/arm64` build cleanly |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 44 gate steps (`spec-tool`, `inventory-check`, `tcb-manifest`, `std-manifest` 103 entries, `std-api-check` 39 packages, `generated-twin`, `adoption-check`, `policy-report`, `license-audit`, `guarantee-check`, `lock-alloc`, `res-kind`, `conformance`, `test-std*`, `test-http-live`, `test-std-ws`, `test-examples`, `test-lab`, `test-modules`, `test-flags`, `test-tcb`, `test-identity`, `test-mutations`, `legacy-audit`, `test-negative`, `test-x10`, `test-cli`, `native-lowering`, `map-lowering`, `test-tls`, `test-std-pem`, `test-std-crypto`, `runtime-lane`, `runtime-race`, `host-trust`, `clean-tree`) pass |
