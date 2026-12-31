# W42 Evidence — Spec 0.36.0 (`Dir.Stat`/`File.Stat`, `std/crypto/blake3`, `http.ClientConn.DoStreamRequest`, Crypto Speedups)

Target: `linux/amd64` EC2 spot host (`c6i.4xlarge`), plus cross-compilation for `darwin/arm64` and `linux/arm64`.

## Deliverables Verified

- **Confined file metadata (`D231`, `SGO-FILE-002` v8, `SGO-FILE-003` v6):** `sgo.FileInfo`, `Dir.Stat`, `File.Stat` (production + `sgo lab`).
  - Runtime test: `TestSGoStat` (matches `os.Stat` exact nanosecond `ModTimeNs`, symlink `PathRejected`, missing `NotFound`).
  - Conformance: `file-stat`, `lab-file-stat` (8-seed deterministic virtual clock sweep).
- **`std/crypto/blake3` (`D232`, `SGO-STD-048` v1):**
  - Package tests: `TestOfficialVectors`, `TestKeyedAndDeriveKey` (cross-checked against official BLAKE3 test vectors and reference `blake3` implementation).
  - Conformance: `std-blake3-basic`.
- **`std/net/http` streaming client uploads (`D233`, `SGO-STD-034` v3):**
  - Package test: `TestClientDoStreamRequest` (fixed `Content-Length`, chunked keep-alive reuse, nil/short-body refusal).
  - Conformance: `std-http-client-stream` (live 150 KiB `*sgo.File` streaming PUT verified with server-side BLAKE3).
- **Pure-S-Go crypto speedups (`D234`):**
  - Zero per-block heap allocations in `std/crypto/aes` and `std/crypto/cipher` GCM; inline constant-shift rotations and 64-bit word XOR in `std/crypto/sha256` and `std/crypto/chacha20poly1305`.
  - All existing Wycheproof, differential crypto, TLS client/server, and QUIC/H3 tests pass unchanged.

## EC2 Gate & Throughput Benchmark Results

Measured on `c6i.4xlarge` (`linux/amd64`, pure S-Go, zero TCB/assembly changes):

- **`std/crypto/blake3` oracle:** 12 input lengths (`0..102400` bytes) × 3 modes (default hash, keyed MAC, `DeriveKey`) = **36/36 exact matches** against the official Rust-backed `blake3` library.
- **Pure-S-Go throughput benchmarks (`c6i.4xlarge`):**
  - `std/crypto/blake3` (64 MiB): **145.1 MB/s** (`441 ms`)
  - `std/crypto/sha256` (64 MiB): **88.2 MB/s** (`726 ms`)
  - `std/crypto/chacha20poly1305` (16 MiB): **65.6 MB/s** (`244 ms`)
  - `std/crypto/aes` + `cipher.NewGCM` (16 MiB): **13.0 MB/s** (`1228 ms`)
  - Loopback TLS 1.3 (`TLS_CHACHA20_POLY1305_SHA256`, 16 MiB): **54.2 MB/s** (`295 ms`)
  - Loopback TLS 1.3 (`TLS_AES_128_GCM_SHA256`, 16 MiB): **12.6 MB/s** (`1268 ms`)
  - End-to-end 64 MiB streaming HTTP/1.1 PUT (`ClientConn.DoStreamRequest` → `ServeStream` + BLAKE3 + SHA-256 + `File.Write` + `File.Sync`): **49.0 MB/s** (`1307 ms`)
- **Full EC2 gate:** passed across all checks (`spec-tool`, `tcb-manifest`, `inventory-check`, `policy-report`, `guarantee-check`, `std-api-check` 48 packages / 1,225 exported declarations, `test-std.py` 48 packages / 128 tests, `test-std-diff.py`, `test-std-crypto.py`, `test-tls.py`, `test-tls-server.py`, `test-std-http.py`, `test-http-live.py`, `test-std-ws.py`, `test-quic-h3.py`, `conformance.py` 862/862 cases, `runtime-lane`, `test-mutations`, and `darwin/arm64` + `linux/arm64` cross-compilation).
