# W33 Plan — HTTP Streaming & `101` Hijack, `std/crypto/sha1`, and `std/net/websocket`

Spec target: `0.28.0` (D208–D210). Zero runtime/TCB changes; 100% pure S-Go standard library.

## Deliverables

1. **`std/io` (`SGO-STD-008` v2, D209):**
   - `EOF() error` and `IsEOF(err error) bool` (true for both `sgo.IsEOF(err)` and `io.EOF()`).
2. **`std/crypto/sha1` (`SGO-STD-038`, D208):**
   - `Size`, `BlockSize`, `New() hash.Hash`, `Sum([]byte) [Size]byte` (FIPS 180-4, no data-dependent branches or tables).
   - Unit tests, conformance fixture `std-sha1-basic`, differential checks against Go `crypto/sha1`.
3. **`std/net/http` Streaming & `101 Switching Protocols` Hijack (`SGO-STD-034` v2, D209):**
   - Preserve `Connection` header on `Write` when `!Close`.
   - `BodyReader`, `ChunkedWriter`, `StreamRequest`, `StreamResponse`, `ReadRequestHead`, `ReadResponseHead`.
   - `ResponseWriter` (`Header`, `WriteHeader`, `Write`, `Hijack`), `StreamHandler`, `ServeStream`, `ServeConnStream`.
   - `(*ClientConn).DoStream` and `(*ClientConn).Hijack`.
   - 100% backward compatibility for existing `0.27.0` callers.
4. **`std/net/websocket` (`SGO-STD-039`, D210):**
   - RFC 6455 client & server handshake (`ComputeAcceptKey`, `IsUpgradeRequest`, `ValidateUpgradeRequest`, `Accept`, `Handshake`), unified `*Conn` (`NewClientConn`, `NewServerConn`), and split full-duplex `*Reader` / `*Writer` (`NewReader`, `NewWriter`).
   - Shareable `Message{Type, Data}` and `CloseError{Code, Text}`.
   - Unit tests, conformance fixture `std-websocket`, live interop & hostile-frame test suite `sgo/scripts/test-std-ws.py` against Go HTTP & RFC 6455 peers (including concurrent 2-task full-duplex `*sgo.Conn` server and lab determinism).
5. **Freeze spec `0.28.0`:**
   - Update `SPEC-STD.md`, `VERSION`, `CHANGELOG.md`, `GUARANTEES.json`, `SGO_TASKS.json`, `README.md`, `sgo/README.md`, `sgo/evidence/w33/README.md`, manifests, identity, `sgo.mod`, `sgo.sum`.
   - Verify full EC2 spot gate (`sgo/scripts/ec2.sh gate --image`), confirm `ec2.sh sweep` clean, merge `w33` into `main`, and push.
