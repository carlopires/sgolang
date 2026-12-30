# W34 evidence: ECDSA signing, ASN.1 DER builder, X.509 keys/CSR/certs, and TLS 1.3 server

Spec 0.29.0 (D211–D214). Branch `w34`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with cross-compile checks for `darwin/arm64`, `linux/amd64`, and `linux/arm64`.

## What changed

- **`std/crypto/ecdsa`** (`SGO-STD-025` v2, D211):
  - Added `(*Curve).Size()`, FIPS 186-5 rejection-sampling `GenerateKey`, constant-time Montgomery-ladder `PublicKey` (branchless `bits.Sub64` selection over complete addition formulas), and deterministic RFC 6979 `Sign` and `SignASN1` across P-224, P-256, P-384, and P-521.
  - Verified bit-for-bit against RFC 6979 Appendix A.2.5 (P-256 + SHA-256) and A.2.6 (P-384 + SHA-384) and cross-verified with Go's `crypto/ecdsa.VerifyASN1`.
- **`std/encoding/asn1`** (`SGO-STD-028` v2, D212):
  - Added reflection-free DER `Builder` (`NewBuilder`, `Bytes`, `AddBytes`, `AddASN1`, `AddASN1Boolean`, `AddASN1Int`, `AddASN1BigIntBytes`, `AddASN1ObjectIdentifier`, `AddASN1BitString`, `AddASN1BitStringBytes`, `AddASN1OctetString`, `AddASN1NULL`, `AddASN1String`, `AddASN1UTCTime`, `AddASN1GeneralizedTime`, `AddASN1Time`) with sticky error propagation.
- **`std/crypto/x509`** (`SGO-STD-029` v4, D213):
  - Added `PrivateKey`, `(PrivateKey).Public()`, `GenerateECDSAKey`, `GenerateEd25519Key`, `ParsePKCS8PrivateKey`, `MarshalPKCS8PrivateKey`, `ParseECPrivateKey`, `MarshalECPrivateKey`, `ParsePKIXPublicKey`, `MarshalPKIXPublicKey`.
  - Added `CertificateRequest`, `CreateCertificateRequest` (PKCS#10), and `CreateCertificate` (X.509 v3 with KeyUsage, ExtKeyUsage, BasicConstraints, SKI/AKI, SAN DNS/Email/IP/URI, and `ExtraExtensions` such as ACME `tls-alpn-01`).
- **`std/crypto/tls`** (`SGO-STD-031` v3, D214):
  - Added RFC 8446 TLS 1.3 `Server(c *sgo.Conn, ent *sgo.Entropy, cfg ServerConfig) (*Conn, error)` with `Certificate`, `LoadX509KeyPair`, `ClientHelloInfo`, dynamic SNI `CertSelector` interface, `ServerConfig`, ALPN negotiation, HelloRetryRequest (for X25519 clients omitting initial key share), ECDSA (P-256/P-384/P-521) & Ed25519 CertificateVerify signing, client `NewSessionTicket` rejection, and `(*Conn).ServerName()`.
- **Tests & fixtures**: `std-ecdsa-sign`, `std-x509-create`, and `std-tls-server` (lab repeat + replay) conformance fixtures; `sgo/scripts/test-tls-server.py` wired into `.github/workflows/sgo-w00.yml` and `sgo/scripts/ec2.sh`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std.py` | 39 std packages, 97 tests passed (`ecdsa`: 2, `asn1`: 3, `x509`: 6, `tls`: 4) |
| `sgo/scripts/test-tls-server.py` | Go `crypto/x509` + `crypto/ecdsa` cross-verification (P-256, P-384, P-521, Ed25519: PKCS#8, SEC1, SPKI, CSR, Cert, ACME `tls-alpn-01` ext); Go `crypto/tls` client + S-Go `tls.Client` against S-Go `tls.Server` (SNI, ALPN, HRR, TLS 1.2/ALPN/SNI rejections); Go `net/http.Client` HTTPS against S-Go `tls.Server` + `http.ServeConnStream`: ok |
| `sgo/scripts/test-tls.py` | 50/50 existing TLS client & hostile scenarios: 0 problem(s) |
| `sgo/scripts/conformance.py run` | 830 passed, 0 failed of 830 (incl. `std-ecdsa-sign`, `std-x509-create`, `std-tls-server` lab repeat + replay) |
| Cross-compile targets | `darwin/arm64`, `linux/amd64`, `linux/arm64` build cleanly |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 45 gate steps (`spec-tool`, `inventory-check`, `tcb-manifest`, `std-manifest` 108 entries, `std-api-check` 39 packages, `generated-twin`, `adoption-check`, `policy-report`, `license-audit`, `guarantee-check`, `lock-alloc`, `res-kind`, `conformance`, `test-std*`, `test-http-live`, `test-std-ws`, `test-tls-server`, `test-examples`, `test-lab`, `test-modules`, `test-flags`, `test-tcb`, `test-identity`, `test-mutations`, `legacy-audit`, `test-negative`, `test-x10`, `test-cli`, `native-lowering`, `map-lowering`, `test-tls`, `test-std-pem`, `test-std-crypto`, `runtime-lane`, `runtime-race`, `host-trust`, `clean-tree`) pass |
