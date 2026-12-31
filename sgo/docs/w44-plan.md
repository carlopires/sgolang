# W44 Plan — Hardened CNSA 2.0 / USG Dec 30 2026 TLS 1.3 & QUIC Defaults (Spec 0.38.0)

Decision: **D239** (`SGO-STD-031` v6), aligned with the December 30, 2026 USG Follow-Up Joint Statement on Post-Quantum Cryptography (NSA Article 4687735).

## Scope (Zero TCB Changes)

1. **`std/crypto/tls` key exchange defaults (`src/sgostd/crypto/tls/kex.sgo`):**
   - Client default: `[SecP384r1MLKEM1024, X25519MLKEM768, CurveP384]` (emits `SecP384r1MLKEM1024` + `CurveP384` initial key shares; classical `X25519` and `CurveP256` opt-in only).
   - Server default: `[SecP384r1MLKEM1024, X25519MLKEM768, MLKEM1024, CurveP384]` (rejects classical `X25519`-only and `CurveP256`-only clients by default).
2. **`std/crypto/tls` cipher suite defaults (`src/sgostd/crypto/tls/record.sgo`, `handshake.sgo`, `server.sgo`, `quic.sgo`):**
   - Default client/server/QUIC suites: `[TLS_AES_256_GCM_SHA384, TLS_CHACHA20_POLY1305_SHA256]` (128-bit `TLS_AES_128_GCM_SHA256` opt-in only).
3. **`std/crypto/tls` signature scheme preference (`src/sgostd/crypto/tls/messages.sgo`):**
   - Prefer ECDSA P-384/P-521 and SHA-384/512 RSA-PSS ahead of P-256/Ed25519/RSA-SHA256.
4. **Verification:**
   - Updated Go 1.26 live interop (`test-tls.py`, `test-tls-server.py`, `gen-lab-tls.py --check`), live UDP QUIC/HTTP/3 (`test-quic-h3.py`), deterministic lab conformance (`std-tls-pqc`, `std-quic-pqc`, `lab-tls-replay`), and full 47-step EC2 `linux/amd64` gate.
