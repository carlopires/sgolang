# S-Go (sgolang)

S-Go is an independent, specification-defined language with structured concurrency, built from a
fork of the Go compiler and runtime (pinned to `go1.27.3`). It has no Go compatibility mode: code
without a valid S-Go specification is not admitted.

## Why S-Go

- **No detached work.** Every task belongs to a `nursery`; leaving the nursery waits for all of its
  tasks, on every exit path, and a failing task cancels its siblings.
- **Resources belong to scopes.** Files, connections, timers, and user resources are released when
  their scope ends; the compiler refuses code that lets one outlive its scope.
- **No data races between tasks.** Mutable values stay in one task; they cross only as copies,
  frozen values, or through synchronized handles.
- **Explicit authority.** Files, network endpoints, clocks, and randomness are capabilities granted in
  `sgo.mod`; there is no ambient access.
- **One result on every target.** `int` is 64 bits everywhere, `float64` arithmetic is IEEE 754
  rounded once per operation and never fused, and maps iterate in insertion order, so a program
  prints the same output on darwin/arm64, linux/amd64, and linux/arm64.
- **Deterministic testing.** The lab configuration runs a program under a seeded scheduler and
  virtual time, records a trace, and replays it exactly.

```go
package main

import (
	"sgo"
	"std/strconv"
)

func main(root *sgo.Context) error {
	nursery (n) {
		a := sgo.Go(n, func(t *sgo.Context) (int, error) { return 20, nil })
		b := sgo.Go(n, func(t *sgo.Context) (int, error) { return 22, nil })
		x := check a.Wait(root)
		y := check b.Wait(root)
		check root.Stdout().WriteString("sum: " + strconv.Itoa(x+y) + "\n")
	} // every task started in n has ended here
	return nil
}
```

This program is the conformance case
[`readme-example`](sgo/testdata/conformance/readme-example/main.sgo); it prints `sum: 42`.

## Status

Spec **0.39.0** (the current version is in [`sgo/spec/VERSION`](sgo/spec/VERSION)). The toolchain
(`sgo build`, `run`, `check`, `test`, `fmt`, `mod`, `lab`, `version`) works on darwin/arm64,
linux/amd64, and linux/arm64. Work packages W00–W45 are complete (W11, fixed stacks, was
investigated and not adopted); W26–W45 added checked `uint32`/`uint64`, pure-S-Go cryptography
(including constant-time RFC 6979 ECDSA signing, NIST ECDH, ASN.1 DER building, BLAKE3, FIPS 202
`std/crypto/sha3`, FIPS 203 `std/crypto/mlkem` ML-KEM-768/1024, and FIPS 204 `std/crypto/mldsa`
ML-DSA-44/65/87), X.509 parsing, chain
verification, key/CSR/certificate creation, a CNSA 2.0-aligned post-quantum hybrid TLS 1.3 client,
server, and QUIC-TLS handshake engine
(defaulting to `SecP384r1MLKEM1024` + `TLS_AES_256_GCM_SHA384` with pinned Mozilla roots, dynamic
SNI, ALPN, and HelloRetryRequest), seeded lab entropy,
`std/bufio`, `std/io` streaming combinators, `std/net/http` (buffered, streaming SSE/chunked,
client streaming uploads, keep-alive `IdleTimeoutMs`/`MaxRequests`, and `101` hijack), crash-safe
confined file rename/sync/stat (`Dir.Rename`, `Dir.Sync`, `File.Sync`, `Dir.Stat`, `File.Stat`),
positional random-access file I/O
and scoped exclusive file locks (`Dir.OpenRW`, `File.ReadAt`, `File.WriteAt`, `File.Truncate`,
`Dir.Lock`, `*sgo.FileLock`),
`Conn.PeerAddr`/`Conn.LocalAddr`/`Listener.Addr`, bounded network grant patterns (CIDR, port `*`,
wildcard hosts, directory-confined Unix wildcards `unix:DIR/*` and `unix:@runtime/*`), scoped UDP
`*sgo.PacketConn` (production + deterministic lab fabric), pure-S-Go QUIC v1 (`std/net/quic` with
streams, flow control, RFC 9002 PTO recovery, and RFC 9221 datagrams), pure-S-Go HTTP/3 and
WebTransport (`std/net/http3` with QPACK, streaming, trailers, Extended CONNECT, and multiplexed
bidi/uni/datagram WebTransport sessions), `std/net/netip`, `std/time` UTC/RFC 3339 and RFC 9110
HTTP-date, `std/net/url`,
reflection-free `std/encoding/json` (with typed field accessors), `std/crypto/sha1`, RFC 6455
`std/net/websocket`, structured JSON/logfmt logging (`std/log/slog`), RFC 9562 UUIDs (`std/uuid`),
value-based CLIs (`std/cli` with `ArgIndex`/`ArgIndices`), `std/encoding/binary` varints,
`std/hash/crc32`, `std/hash/fnv`, pure-S-Go `std/compress/snappy`, and pure-S-Go
`std/compress/gzip`. The language is still evolving: each spec version
is frozen, and changes are recorded in [`sgo/spec/CHANGELOG.md`](sgo/spec/CHANGELOG.md).

## Getting started

- Build from source (needs only the pinned bootstrap, fetched by the script):
  `sgo/scripts/build-stage0.sh`, which installs `pkg/tool/<os>_<arch>/sgo`.
- Install a release archive: [`sgo/docs/INSTALL.md`](sgo/docs/INSTALL.md).
- Examples: [`sgo/examples/`](sgo/examples/) (Happy Eyeballs, an HTTP/1.1 server, an HTTPS client,
  a CLI, pipeline, service, lab replay).

## Documentation

- Specification: [`sgo/spec/`](sgo/spec/README.md) (normative clauses) and the published guarantees,
  [`sgo/docs/GUARANTEES.md`](sgo/docs/GUARANTEES.md).
- Design: [`sgo/SGO_LANGUAGE_CONSTITUTION.md`](sgo/SGO_LANGUAGE_CONSTITUTION.md),
  [`sgo/SGO_DECISIONS.md`](sgo/SGO_DECISIONS.md), and the full bundle in [`sgo/`](sgo/README.md).

Licensed under Go's BSD-style license; see [`LICENSE`](LICENSE) and [`PATENTS`](PATENTS).
