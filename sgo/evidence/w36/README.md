# W36 evidence: QUIC-TLS 1.3, pure-S-Go QUIC v1 (`std/net/quic`), and HTTP/3 (`std/net/http3`)

Spec 0.31.0 (D217–D219). Branch `w36`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with full 47-step verification.

## What changed

- **`std/crypto/tls` QUIC-TLS 1.3 handshake engine** (`SGO-STD-031` v4, D217):
  - Added pure, zero-I/O `QUICConn` (`QUICClient`, `QUICServer`, `NextEvent`, `HandleData`, `PeerTransportParameters`, `NegotiatedProtocol`, `ServerName`, `CipherSuite`, `PeerCertificates`, `QUICEvent`, encryption level & event constants).
  - Exchanges raw TLS 1.3 handshake messages (empty `legacy_session_id`, no TLS record framing or ChangeCipherSpec) with mandatory extension `0x0039` (`quic_transport_parameters`), reusing `std/crypto/tls`'s RFC 8446 parser/builder, X.509 verification, dynamic SNI `CertSelector`, ALPN negotiation, and ECDSA/Ed25519/RSA-PSS signing/verification.
- **`std/net/quic` pure-S-Go QUIC v1 transport** (`SGO-STD-040`, D218):
  - Wire & cryptography: RFC 9000 variable-length integers (`VarintLen`, `AppendVarint`, `ConsumeVarint`), Initial/Handshake/1-RTT packet encoding and coalesced datagram parsing, 1200-byte Client Initial padding, HKDF-Expand-Label (`quic key`/`quic iv`/`quic hp`), AES-128-GCM, AES-256-GCM, and ChaCha20-Poly1305 AEAD, AES-ECB and ChaCha20 header protection, RFC 9001 Retry Integrity Tag (`ComputeRetryIntegrityTag`), RFC 9000 Appendix A.3 packet number reconstruction, transport parameters including RFC 9221 `max_datagram_frame_size`, and complete QUIC v1 + `DATAGRAM` (`0x30`/`0x31`) frame codec.
  - Transport engine: single-task actor owning out-of-order stream reassembly, connection and per-stream flow control (`MAX_DATA`/`MAX_STREAM_DATA`/`MAX_STREAMS`), RFC 9002 RTT estimation, packet-threshold and time-threshold loss detection, PTO probe retransmission, idle timeout, and `DATAGRAM` queues.
  - Structured concurrency API: `Connect(n *sgo.Nursery, ...)` and `Serve(c *sgo.Context, ...)` own all UDP readers and connection actors inside explicit nurseries; shareable value handles `Conn` and `Stream` (implementing `std/io.ReadWriter`) carry only immutable metadata and channels with zero shared mutable state and automatic cancellation.
- **`std/net/http3` pure-S-Go HTTP/3 and QPACK** (`SGO-STD-041`, D219):
  - QPACK (RFC 9204, zero dynamic table for zero head-of-line blocking): frozen (`sgo.Freeze`) 99-entry RFC 9204 Appendix A static table and frozen RFC 7541 Appendix B canonical Huffman codec (`EncodeHeaders`, `DecodeHeaders`), strict RFC 7541 section 5.2 EOS/padding checks, and RFC 9114 section 4.2.2 field-section size enforcement.
  - HTTP/3 framing (RFC 9114, RFC 9220, RFC 9297): Control and QPACK unidirectional streams, `SETTINGS` (including `SETTINGS_ENABLE_CONNECT_PROTOCOL` and `SETTINGS_H3_DATAGRAM`, rejecting forbidden HTTP/2 IDs and duplicates, skipping GREASE/unknown frames and streams), `HEADERS`, `DATA`, trailers, and `GOAWAY`.
  - Structured server & client: `Serve`, `ServeConn`, `Handler.ServeHTTP3` (one task per request stream inside a connection nursery), streaming `BodyReader` and `ResponseWriter` (with `WriteTrailers` and `Stream()` for Extended CONNECT / WebTransport), and shareable `ClientConn` (`Connect`, `NewClientConn`, `Do`, `OpenRequest`).
- **Tests & fixtures**: `src/sgostd/crypto/tls/quic_test.sgo`, `src/sgostd/net/quic/{crypto_test,quic_test}.sgo` (RFC 9000 Appendix A + RFC 9001 Appendix A.1/A.4/A.5 vectors), `src/sgostd/net/http3/http3_test.sgo` (RFC 7541 C.4 + all 99 RFC 9204 static entries), deterministic `sgo lab` 8-seed conformance fixtures (`std-quic-basic`, `std-http3-basic`), and live UDP + packet-loss recovery test `sgo/scripts/test-quic-h3.py` wired into `.github/workflows/sgo-w00.yml` and `sgo/scripts/ec2.sh`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std.py` | 41 packages, 105 tests passed (`tls` 5/5, `quic` 4/4 incl. RFC 9001 Appendix A vectors, `http3` 3/3 incl. RFC 7541/9204 vectors) |
| `sgo/scripts/conformance.py run` | 842 passed, 0 failed of 842 (incl. `std-quic-basic` & `std-http3-basic` 8-seed deterministic lab sweeps) |
| `sgo/scripts/test-quic-h3.py` | IPv4 + IPv6 QUIC v1 across all 3 TLS 1.3 cipher suites & ECDSA P-256/P-384/Ed25519 dynamic SNI `CertSelector` + 300 KiB multi-window flow control + 8 concurrent streams + uni-streams + `DATAGRAM`; 6-packet-drop RFC 9002 PTO recovery; live HTTP/3 SSE, 64 KiB chunked POST+trailers, and RFC 9220 Extended CONNECT tunnel: pass |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 47 gate steps (`spec-tool`, `inventory-check`, `tcb-manifest`, `std-manifest`, `std-api-check`, `generated-twin`, `adoption-check`, `policy-report`, `license-audit`, `guarantee-check`, `lock-alloc`, `res-kind`, `conformance`, `test-std*`, `test-http-live`, `test-std-ws`, `test-tls-server`, `test-udp`, `test-quic-h3`, `test-examples`, `test-lab`, `test-modules`, `test-flags`, `test-tcb`, `test-identity`, `test-mutations`, `legacy-audit`, `test-negative`, `test-x10`, `test-cli`, `native-lowering`, `map-lowering`, `test-tls`, `test-std-pem`, `test-std-crypto`, `runtime-lane`, `runtime-race`, `host-trust`, `clean-tree`) pass |
