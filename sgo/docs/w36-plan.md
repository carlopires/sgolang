# W36 plan — Pure S-Go QUIC v1 (`std/net/quic`) and HTTP/3 (`std/net/http3`) (spec 0.31.0)

Decisions: D217, D218, D219. Branch: `w36`.

## Goals

Deliver production-grade, pure-S-Go QUIC v1 (RFC 9000/9001/9002/9221) and HTTP/3 (RFC 9114/9204/9220/9297) built strictly with S-Go's structured concurrency (`nursery`, explicit scopes, zero hidden goroutines, zero shared mutable state), clean `check` propagation, explicit capabilities (`*sgo.PacketConn`, `*sgo.Entropy`, `*sgo.Clock`), and full deterministic `sgo lab` replay:

1. **`std/crypto/tls` (`SGO-STD-031` v4, D217):**
   - Pure, zero-I/O `QUICConn` (`QUICClient`, `QUICServer`, `NextEvent`, `HandleData`, `PeerTransportParameters`, `NegotiatedProtocol`, `ServerName`, `CipherSuite`, `PeerCertificates`) carrying extension `0x0039` (`quic_transport_parameters`) and reusing `std/crypto/tls`'s RFC 8446 parser/builder, X.509 verifier, SNI `CertSelector`, ALPN negotiation, and ECDSA/Ed25519/RSA-PSS signing/verification.

2. **`std/net/quic` (`SGO-STD-040`, D218):**
   - Wire & crypto: RFC 9000 varints, Initial/Handshake/1-RTT packet encoding/coalescing, 1200-byte Client Initial padding, AES-128-GCM / AES-256-GCM / ChaCha20-Poly1305 AEAD + AES-ECB/ChaCha20 header protection, Retry integrity tag (bit-for-bit verified against RFC 9001 Appendix A.1–A.5!), transport parameters incl. `max_datagram_frame_size`, complete frame codec incl. `DATAGRAM` (`0x30`/`0x31`).
   - State machine & recovery: out-of-order stream reassembly, connection + stream flow control (`MAX_DATA`/`MAX_STREAM_DATA`/`MAX_STREAMS`), RFC 9002 RTT estimation & PTO loss recovery.
   - Structured API: `Connect(n *sgo.Nursery, ...)` and `Serve(c *sgo.Context, ...)`, shareable channel-backed value handles `Conn` and `Stream` (implementing `io.ReadWriter` directly with automatic cancellation).

3. **`std/net/http3` (`SGO-STD-041`, D219):**
   - QPACK (RFC 9204): frozen 99-entry static table + frozen RFC 7541 Huffman codec, strict HTTP/3 pseudo-header and lowercase validation.
   - HTTP/3 framing (RFC 9114): Control + QPACK uni streams, `SETTINGS` (incl. RFC 9220 Extended CONNECT & RFC 9297 H3 Datagrams), `HEADERS`, `DATA`, trailers, `GOAWAY`, GREASE/unknown frame skipping.
   - Server & client: `Serve`, `ServeConn`, `Handler`, streaming `ResponseWriter` (with `Stream()` access for Extended CONNECT/WebTransport), `ClientConn` (`Connect`, `NewClientConn`, `Do`, `OpenRequest`).

4. **Verification:**
   - Package unit tests (`tls`, `quic` RFC 9001 Appendix A vectors, `http3` QPACK + framing), `sgo/testdata/conformance/std-quic-basic` (lab sweep), `sgo/testdata/conformance/std-http3-basic` (lab sweep), live UDP test script `sgo/scripts/test-quic-h3.py`, and full 47-step EC2 spot gate.
