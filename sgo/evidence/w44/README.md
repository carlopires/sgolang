# W44 Evidence — Spec 0.38.0 (Hardened CNSA 2.0 / USG Dec 30 2026 TLS 1.3 & QUIC Defaults)

Target: `linux/amd64` EC2 spot host, plus cross-compilation for `darwin/arm64` and `linux/arm64`.

## Deliverables Verified

- **`std/crypto/tls` (`D239`, `SGO-STD-031` v6):**
  - Default client groups `[SecP384r1MLKEM1024, X25519MLKEM768, CurveP384]` (initial key shares: `SecP384r1MLKEM1024` + `CurveP384`); default server groups `[SecP384r1MLKEM1024, X25519MLKEM768, MLKEM1024, CurveP384]`; classical `X25519` and `CurveP256` disabled by default (opt-in via `CurvePreferences`).
  - Default cipher suites `[TLS_AES_256_GCM_SHA384, TLS_CHACHA20_POLY1305_SHA256]`; 128-bit `TLS_AES_128_GCM_SHA256` disabled by default (opt-in via `CipherSuites`).
  - Client `signature_algorithms` prioritizes ECDSA P-384/P-521 and RSA-PSS-384/512 ahead of P-256/Ed25519/RSA-SHA256.
  - Package test `TestQUICHandshake`: verifies default `SecP384r1MLKEM1024` + `TLS_AES_256_GCM_SHA384`, explicit groups, HRR negotiation to `X25519MLKEM768`, and rejection of classical-X25519-only clients by default server.
  - Live Go 1.26 interop:
    - `sgo/scripts/test-tls.py`: verifies default `TLS_AES_256_GCM_SHA384`, 1-RTT `SecP384r1MLKEM1024`, HRR `X25519MLKEM768`, 1-RTT `CurveP384`, explicit `TLS_AES_128_GCM_SHA256` opt-in, plus 26 hostile-server and 13 encrypted-flight MITM cases.
    - `sgo/scripts/test-tls-server.py`: verifies default Go 1.26 client + `net/http` HTTPS negotiating `SecP384r1MLKEM1024` + `TLS_AES_256_GCM_SHA384`, explicit `X25519MLKEM768`, HRR upgrade from `CurveP256` to `CurveP384`, S-Go-to-S-Go `SecP384r1MLKEM1024`, and rejection of classical-X25519-only clients.
    - `sgo/scripts/gen-lab-tls.py --check`: verifies deterministic Go 1.26 ↔ S-Go `CurveP384` + `TLS_AES_256_GCM_SHA384` lab replay from default client `SecP384r1MLKEM1024` + `CurveP384` key shares.
    - `sgo/scripts/test-quic-h3.py`: verifies default `SecP384r1MLKEM1024` + `TLS_AES_256_GCM_SHA384` over live UDP QUIC v1 & HTTP/3 + WebTransport + packet-loss PTO recovery.
  - Conformance: `std-tls-pqc`, `std-quic-pqc`, `lab-tls-replay` (deterministic `repeat` + `replay`).
- **TCB footprint:** 31 packages, 77 files changed from upstream (**zero TCB expansion**).
