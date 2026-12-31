# W45 Plan — HTTP Service Ergonomics, Pure-S-Go ML-DSA (FIPS 204), and Pure-S-Go Gzip (Spec 0.39.0)

Decisions: **D240–D242** (`SGO-STD-008` v3, `SGO-STD-010` v3, `SGO-STD-034` v4, `SGO-STD-044` v2, `SGO-STD-051` v1, `SGO-STD-052` v1).

## Scope (Zero TCB Changes)

1. **`std/cli` (`SGO-STD-044` v2, D240):**
   - Track standalone argv indices for every value supplied to repeating `cli.Strings`/`cli.Ints` flags and positional arguments, exposed via `(*Call).ArgIndices(name string) []int` (`-1` sentinel for inline `--flag=value` or comma-split entries).
2. **`std/net/http` (`SGO-STD-034` v4, D240):**
   - Add `Limits.IdleTimeoutMs` (applied between keep-alive requests when `> 0`, falling back to `ReadTimeoutMs`) and `Limits.MaxRequests` (emitting `Connection: close` on the `MaxRequests`-th response when `> 0`) across both `ServeConn` and `ServeConnStream`.
3. **`std/io` (`SGO-STD-008` v3, D240):**
   - Add `Copy`, `CopyN`, `ReadAll(r Reader, max int)`, `LimitReader` (`*LimitedReader`), and `TeeReader` (`*Tee`), respecting `SGO-RES-006` resource ties.
4. **`std/time` (`SGO-STD-010` v3, D240):**
   - Add RFC 9110 §5.6.7 `FormatHTTP(unixSec int) string` (IMF-fixdate) and `ParseHTTP(s string) (int, error)` (IMF-fixdate, obsolete RFC 850 with deterministic 1969/2000 pivot, and ANSI C `asctime`).
5. **`std/crypto/mldsa` (`SGO-STD-051` v1, D241):**
   - Pure-S-Go NIST FIPS 204 **ML-DSA-44**, **ML-DSA-65**, and **ML-DSA-87** (CNSA 2.0) over `std/crypto/sha3` with explicit `*sgo.Entropy`, frozen NTT twiddle roots (`sgo.Freeze`), and constant-time field arithmetic (`std/bits`).
6. **`std/compress/gzip` (`SGO-STD-052` v1, D242):**
   - Pure-S-Go RFC 1952 gzip and RFC 1951 DEFLATE (`Compress`, `CompressLevel`, `Decompress`, `DecompressLimit`), with stored, fixed Huffman, and package-merge length-limited dynamic Huffman blocks, LZ77 hash-chain + lazy matching, concatenated multi-member decoding, and bounded decompression limits.
7. **Verification:**
   - Package tests (`cli`, `io`, `time`, `net/http`, `crypto/mldsa` NIST FIPS 204 CAST + 100-iter accumulated SHAKE128 vectors, `compress/gzip`), C2SP Wycheproof ML-DSA-44/65/87 verify & deterministic sign-seed suites (`test-std-crypto.py`), bidirectional Go 1.26 `compress/gzip` interop and `net/http` HTTP-date differential checks (`test-std-diff.py`), 6 new conformance fixtures (`std-mldsa-basic`, `std-gzip-basic`, `std-io-copy`, `std-time-http`, `std-cli-argindices`, `std-http-limits`), and full 47-step EC2 `linux/amd64` gate.
