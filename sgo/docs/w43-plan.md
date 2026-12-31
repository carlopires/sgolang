# W43 Plan — Post-Quantum Cryptography & TLS 1.3 / QUIC Hybrid Key Exchange (Spec 0.37.0)

In response to the December 30, 2026 USG Follow-Up Joint Statement on Post-Quantum Cryptography (NSA/CISA/NIST/ODNI/ONCD), W43 upgrades S-Go's standard cryptographic and transport stack to NIST FIPS 202 / FIPS 203 post-quantum key exchange and CNSA 2.0 curves with **zero TCB expansion**:

1. **`std/crypto/sha3` (`SGO-STD-049`, D235):** Pure-S-Go NIST FIPS 202 `SHA3-224`, `SHA3-256`, `SHA3-384`, `SHA3-512`, `SHAKE128`, and `SHAKE256` with frozen round constants (`sgo.Freeze`) and inline constant-shift Keccak-f[1600] rotations.
2. **`std/crypto/mlkem` (`SGO-STD-050`, D236):** Pure-S-Go NIST FIPS 203 `ML-KEM-768` and `ML-KEM-1024` over `std/crypto/sha3` with explicit `*sgo.Entropy`, overflow-free constant-time field reduction/compression, FIPS 203 Section 7.2 modulus checks, and constant-time implicit rejection.
3. **`std/crypto/ecdsa` ECDH (`SGO-STD-025` v3, D237):** Constant-time `ECDH(c *Curve, priv, peerPub []byte) ([]byte, error)` over the existing Montgomery ladder on NIST curves P-224, P-256, P-384, and P-521.
4. **`std/crypto/tls` (`SGO-STD-031` v5) & `std/net/quic` (`SGO-STD-040` v2, D237–D238):**
   - NamedGroup constants (`X25519MLKEM768` `0x11ec`, `SecP384r1MLKEM1024` `0x11ed`, `SecP256r1MLKEM768` `0x11eb`, `MLKEM1024` `0x0202`, `CurveP384` `0x0018`, `CurveP256` `0x0017`, `X25519` `0x001d`) and cipher suite constants.
   - `CurvePreferences []int` on `tls.Config` and `tls.ServerConfig`, `CurveID() int` on `*tls.Conn`, `*tls.QUICConn`, and `quic.Conn`.
   - Default client & server preference for `X25519MLKEM768` (with 1-RTT fallback to `X25519` for classical peers) plus full HelloRetryRequest group negotiation across TCP TLS 1.3 and multi-packet Initial QUIC v1 / HTTP/3.
5. **Verification:** Differential tests against Go 1.26 (`crypto/sha3`, `crypto/mlkem`, `crypto/ecdh`), bidirectional Go 1.26 ↔ S-Go ML-KEM encapsulation/decapsulation, bidirectional Go 1.26 ↔ S-Go PQ TLS 1.3 interop (`X25519MLKEM768`, `SecP384r1MLKEM1024`, `MLKEM1024`, `CurveP384`, HRR PQ upgrade), live UDP QUIC & HTTP/3 multi-packet PQC + packet-loss PTO tests, 4 new conformance fixtures (`std-sha3-basic`, `std-mlkem-basic`, `std-tls-pqc`, `std-quic-pqc`), and full EC2 linux/amd64 gate + warm `0.37.0` AMI.
