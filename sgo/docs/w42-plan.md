# W42 Plan — Storage Gateway & Crypto Throughput Foundations (`Stat`, `blake3`, HTTP Streaming Client Uploads, Pure-S-Go Crypto Speedups)

Spec target: **0.36.0** (D231–D234; `SGO-FILE-002` v8, `SGO-FILE-003` v6, `SGO-STD-034` v3, `SGO-STD-048` v1).

## Goals

Prepare S-Go for high-throughput HTTP storage gateways (such as `ustore-cstore` with local-disk and Google Drive/cloud backends) while keeping `xattrs` and unreviewed assembly out of the TCB:

1. **Confined file metadata (`D231`):**
   - `sgo.FileInfo{Size int, ModTimeNs int, IsDir bool}` (plain shareable value struct).
   - `(*sgo.Dir).Stat(path string) (sgo.FileInfo, error)` and `(*sgo.File).Stat() (sgo.FileInfo, error)` over existing `fstatat`/`fstat` syscalls (`linux/amd64`, `linux/arm64`, `darwin/arm64`) with symlink refusal (`PathRejected`), non-regular refusal (`NotRegularFile`), and deterministic virtual `ModTimeNs` in `sgo lab`.
2. **`std/crypto/blake3` (`SGO-STD-048`, `D232`):**
   - Pure-S-Go BLAKE3 hash (`Sum256`, `Sum512`, `New() hash.Hash`, `NewHasher`), keyed MAC (`NewKeyed`), context-bound KDF (`DeriveKey`, `NewDeriveKey`), and seekable `XOF` (`Read`, `Seek`) with unrolled 7-round compression and fast full-chunk path.
3. **`std/net/http` streaming client uploads (`SGO-STD-034` v3, `D233`):**
   - `(*ClientConn).DoStreamRequest(task, req, body io.Reader, contentLength int) (*StreamResponse, error)` supporting fixed `Content-Length` and chunked transfer encoding in 64 KiB chunks.
   - Eliminate whole-body string concatenation in `Request.Write` and `Response.Write`.
4. **Pure-S-Go crypto hot-path speedups (`D234`) + EC2 throughput benchmark:**
   - Remove per-16-byte heap allocations in `std/crypto/aes` and `std/crypto/cipher` GCM (`[8]uint64` / `[16]byte` stack arrays + 64-bit CTR XOR).
   - Inline constant-shift rotations in `std/crypto/sha256` and `std/crypto/chacha20poly1305`, 64-bit XOR in ChaCha20, and zero-copy full-block reads in Poly1305.
   - Benchmark real MB/s on EC2 for `sha256`, `blake3`, `aes-128-gcm`, `chacha20poly1305`, and loopback TLS 1.3 streaming transfer.
