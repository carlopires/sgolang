# W34 Plan — ECDSA Signing, ASN.1 DER Builder, X.509 Keys/CSR/Certs, and TLS 1.3 Server

Spec target: `0.29.0` (D211–D214). Zero runtime/TCB changes; 100% pure S-Go standard library.

## Deliverables

1. **`std/crypto/ecdsa` (`SGO-STD-025` v2, D211):**
   - `(*Curve).Size() int`, `GenerateKey(c, ent)`, `PublicKey(c, priv)`, `Sign(c, priv, hash)`, `SignASN1(c, priv, hash)`.
   - Constant-time Montgomery ladder scalar multiplication; deterministic RFC 6979 nonces.
2. **`std/encoding/asn1` (`SGO-STD-028` v2, D212):**
   - Reflection-free DER `Builder` (`NewBuilder`, `Bytes`, `AddBytes`, `AddASN1`, `AddASN1Boolean`, `AddASN1Int`, `AddASN1BigIntBytes`, `AddASN1ObjectIdentifier`, `AddASN1BitString`, `AddASN1BitStringBytes`, `AddASN1OctetString`, `AddASN1NULL`, `AddASN1String`, `AddASN1UTCTime`, `AddASN1GeneralizedTime`, `AddASN1Time`).
3. **`std/crypto/x509` (`SGO-STD-029` v4, D213):**
   - `PrivateKey` (`Public()`), `GenerateECDSAKey`, `GenerateEd25519Key`.
   - `ParsePKCS8PrivateKey`, `MarshalPKCS8PrivateKey`, `ParseECPrivateKey`, `MarshalECPrivateKey`, `ParsePKIXPublicKey`, `MarshalPKIXPublicKey`.
   - `CertificateRequest`, `CreateCertificateRequest`, `CreateCertificate` (incl. SANs, KeyUsage, ExtKeyUsage, BasicConstraints, SKI/AKI, custom extensions such as ACME `tls-alpn-01`).
4. **`std/crypto/tls` (`SGO-STD-031` v3, D214):**
   - `Certificate`, `LoadX509KeyPair`, `ClientHelloInfo`, `CertSelector`, `ServerConfig`, `Server(c, ent, cfg)`, `(*Conn).ServerName()`.
   - Full RFC 8446 TLS 1.3 server handshake (X25519 + HelloRetryRequest, ECDSA P-256/P-384/P-521 + Ed25519, SNI, ALPN, KeyUpdate).
5. **Verification & Spec `0.29.0` Freeze:**
   - Unit tests in `ecdsa`, `asn1`, `x509`, `tls`.
   - Conformance fixtures: `std-ecdsa-sign`, `std-x509-create`, `std-tls-server`.
   - Live Go interop & differential suite `sgo/scripts/test-tls-server.py`: ECDSA/RFC 6979/ASN.1/PKCS#8/SEC1/CSR/Cert creation cross-verified with Go `crypto/x509` & `crypto/ecdsa`; Go `crypto/tls` client (incl. P-256-first triggering HelloRetryRequest, SNI, ALPN, all 3 cipher suites, ECDSA P-256/P-384 + Ed25519 certs, `http.Client` HTTPS GET/POST, hostile TLS 1.2 / bad-ALPN / unknown-SNI) against S-Go `tls.Server`; S-Go `tls.Client` against S-Go `tls.Server`!
   - Full EC2 spot gate (`sgo/scripts/ec2.sh gate --image`), confirm `ec2.sh sweep` clean, merge `w34` into `main`, push.
