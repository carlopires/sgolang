# W45 Evidence — Spec 0.39.0 (HTTP Service Ergonomics, Pure-S-Go ML-DSA, and Pure-S-Go Gzip)

Target: `linux/amd64` EC2 spot host, plus cross-compilation for `darwin/arm64` and `linux/arm64`.

## Deliverables Verified

- **`std/cli` (`D240`, `SGO-STD-044` v2):**
  - `(*Call).ArgIndices(name string) []int` tracking standalone word indices for repeating `cli.Strings`/`cli.Ints` flags and positional arguments (returning `-1` for inline `--flag=value` or comma-split entries).
  - Package test `TestArgIndices` and conformance fixture `std-cli-argindices` (paired with `root.OpenArg`).
- **`std/net/http` (`D240`, `SGO-STD-034` v4):**
  - `Limits.IdleTimeoutMs` and `Limits.MaxRequests` enforced across `ServeConn` and `ServeConnStream`.
  - Package test `TestMaxRequestsAndIdleTimeout` and deterministic 8-seed lab conformance fixture `std-http-limits`.
- **`std/io` (`D240`, `SGO-STD-008` v3):**
  - `Copy`, `CopyN`, `ReadAll(r, max)`, `LimitReader` (`*LimitedReader`), and `TeeReader` (`*Tee`).
  - Package test `TestCopyLimitTeeAndReadAll` and conformance fixture `std-io-copy`.
- **`std/time` (`D240`, `SGO-STD-010` v3):**
  - RFC 9110 §5.6.7 `FormatHTTP` and `ParseHTTP` (IMF-fixdate, RFC 850 with deterministic 1969/2000 pivot, ANSI C `asctime`).
  - Package test `TestHTTPDate`, conformance fixture `std-time-http`, and differential checks against Go 1.26 `net/http.TimeFormat`/`ParseTime` in `sgo/scripts/test-std-diff.py`.
- **`std/crypto/mldsa` (`D241`, `SGO-STD-051` v1):**
  - Pure-S-Go NIST FIPS 204 ML-DSA-44, ML-DSA-65, and ML-DSA-87 over `std/crypto/sha3` with explicit `*sgo.Entropy` and constant-time field arithmetic.
  - Package tests `TestFIPS204CAST` (NIST ACVP ML-DSA-44 CAST vector), `TestAccumulatedFIPS204` (100-iteration accumulated SHAKE128 vectors for ML-DSA-44, ML-DSA-65, and ML-DSA-87 matching Go 1.27's `crypto/mldsa`), and `TestHedgedSignAndRejections`.
  - Official C2SP Wycheproof `mldsa_44/65/87_verify_test.json` and deterministic `mldsa_44/65/87_sign_seed_test.json` suites in `sgo/scripts/test-std-crypto.py`.
  - Conformance fixture `std-mldsa-basic`.
- **`std/compress/gzip` (`D242`, `SGO-STD-052` v1):**
  - Pure-S-Go RFC 1952 gzip and RFC 1951 DEFLATE (`Compress`, `CompressLevel`, `Decompress`, `DecompressLimit`) with stored, fixed Huffman, and length-limited package-merge dynamic Huffman blocks, LZ77 hash-chain + lazy matching, concatenated multi-member decoding, and `DecompressLimit` enforcement.
  - Package tests `TestRoundTripLevels` and `TestConcatenatedAndLimit`, conformance fixture `std-gzip-basic`, and bidirectional Go 1.26 `compress/gzip` interop (`gzip-interop` in `sgo/scripts/test-std-diff.py`).
- **TCB footprint:** 31 packages, 77 files changed from upstream (**zero TCB expansion**).
