# W43 Evidence — Spec 0.37.0 (Post-Quantum Cryptography: `std/crypto/sha3`, `std/crypto/mlkem`, P-384 ECDH, Hybrid PQC TLS 1.3 & QUIC)

Target: `linux/amd64` EC2 spot host (`c6i.4xlarge`), plus cross-compilation for `darwin/arm64` and `linux/arm64`.

## Deliverables Verified

- **`std/crypto/sha3` (`D235`, `SGO-STD-049` v1):**
  - Package tests: `TestFIPS202Vectors`, `TestStreamingCloneAndZeroValue`.
  - Differential vs Go 1.26 `crypto/sha3` (`sgo/scripts/test-std-crypto.py`): **234/234 results, 0 differ** (seed 1).
  - Conformance: `std-sha3-basic`.
- **`std/crypto/mlkem` (`D236`, `SGO-STD-050` v1):**
  - Package tests: `TestMLKEM768RoundTripAndReject`, `TestMLKEM1024RoundTripAndReject`.
  - Differential & live cross-encapsulation vs Go 1.26 `crypto/mlkem` (`sgo/scripts/test-std-crypto.py`): **30/30 results, 0 differ** + live bidirectional `mlkem-interop` (`ML-KEM-768` and `ML-KEM-1024` Go ↔ S-Go round-trips identical).
  - Conformance: `std-mlkem-basic`.
- **`std/crypto/ecdsa.ECDH` (`D237`, `SGO-STD-025` v3):**
  - Package test: `TestECDH` (P-256, P-384, P-521 symmetry + off-curve/zero/nil rejections).
  - Differential vs Go 1.26 `crypto/ecdh` (`sgo/scripts/test-std-crypto.py`): **26/26 results, 0 differ** across P-256, P-384, and P-521.
- **`std/crypto/tls` (`D237`, `SGO-STD-031` v5) & `std/net/quic` (`D238`, `SGO-STD-040` v2):**
  - Default `X25519MLKEM768` (`0x11ec`), plus `SecP384r1MLKEM1024` (`0x11ed`), `SecP256r1MLKEM768` (`0x11eb`), `MLKEM1024` (`0x0202`), `CurveP384` (`0x0018`), `CurveP256` (`0x0017`), `X25519` (`0x001d`) with full HelloRetryRequest group negotiation and zero TCB changes.
  - Package tests: `TestParseClientHelloRoundTrip`, `TestQUICHandshake` (default `X25519MLKEM768`, explicit `SecP384r1MLKEM1024`/`MLKEM1024`/`CurveP384`/`X25519`, HRR PQ upgrade).
  - Live Go 1.26 interop:
    - `sgo/scripts/test-tls.py`: **55/55 OK (`0 problem(s)`)** — live Go 1.26 server interop across `X25519MLKEM768`, `SecP256r1MLKEM768`, `SecP384r1MLKEM1024`, HRR upgrade to `SecP384r1MLKEM1024`, `CurveP384`, plus 26 hostile-server and 13 encrypted-flight MITM scenarios.
    - `sgo/scripts/test-tls-server.py`: **PASS** — live Go 1.26 client + `net/http` HTTPS negotiating `X25519MLKEM768`, `SecP384r1MLKEM1024`, `CurveP384`, and HRR against S-Go `tls.Server`.
    - `sgo/scripts/gen-lab-tls.py --check`: **ok** (`1414+64` client bytes, `666+36` server bytes, deterministic lab replay).
  - Live UDP QUIC & HTTP/3 multi-packet Initial PQ handshakes + packet-loss PTO recovery: `sgo/scripts/test-quic-h3.py` (**PASS: `quic=5 cases, lossy-dropped=6, h3=ok`** — default `X25519MLKEM768` IPv4/IPv6 + explicit `SecP384r1MLKEM1024` + HTTP/3 + WebTransport).
  - Conformance: `std-tls-pqc`, `std-quic-pqc`, `lab-tls-replay` (deterministic lab `repeat` + `replay`).

## EC2 Full Gate Summary

- **TCB footprint:** 31 packages, 77 files changed from upstream (**zero TCB expansion**).
- **Spec & stdlib:** 193 clauses (`0.37.0`), 50 stdlib packages, 1,292 exported declarations, 133 stdlib unit tests, 866 conformance fixtures, full Wycheproof / x509-limbo / x509-roots / Go 1.26 differential crypto & TLS suites, runtime lane + race + mutation tests, and 3-target cross-compilation (`darwin/arm64`, `linux/amd64`, `linux/arm64`).
