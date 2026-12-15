# W30 plan: HTTP/1.1 as `std/net/http` (D203)

HTTP over any byte stream: a `*sgo.Conn`, a `*tls.Conn`, or anything else that is a
`std/io.ReadWriter`. The package never dials or listens; the program does, under its grants, and
hands the stream over. Concurrency stays in the program's nurseries.

## Step 1: `std/bufio`

A buffered reader over `std/io.Reader`, so protocol code needs only `Read` and `Write` from the
stream (a `*tls.Conn` has no `ReadLine`). Proven by a probe: a struct holding an `io.Reader`,
built over both a `*sgo.Conn` and a `*tls.Conn`, passes the resource rules (it is tied to the
scope that owns the connection).

- `type Reader`; `func NewReader(r io.Reader) *Reader`
- `func (b *Reader) Read(limit int) (string, error)` (buffered bytes first)
- `func (b *Reader) ReadLine(limit int) (string, error)` (without `\n`; longer than `limit` is an error)
- `func (b *Reader) ReadN(n int) (string, error)` (exactly n bytes, or an error)
- `func (b *Reader) Buffered() int`

## Step 2: `std/net/http` messages

- `type Header` (canonical keys as Go's `textproto.CanonicalMIMEHeaderKey`; repeated values kept
  in order): `Add`, `Set`, `Get`, `Values`, `Del`, `Keys` (sorted, the order Go writes);
  `func CanonicalHeaderKey(s string) string`.
- `type Request` (`Method`, `Target`, `Proto`, `Host`, `Header`, `Body`, `Close`) and
  `type Response` (`StatusCode`, `Status`, `Proto`, `Header`, `Body`, `Close`).
- `type Limits` (`HeaderBytes`, `BodyBytes`): every read has explicit limits.
- `func ReadRequest(r *bufio.Reader, lim Limits) (*Request, error)`;
  `func ReadResponse(r *bufio.Reader, method string, lim Limits) (*Response, error)`;
  `func (*Request) Write(w io.Writer) error`; `func (*Response) Write(w io.Writer) error`.
- Bodies: `Content-Length`, chunked (trailers read and dropped, as Go's client does by default),
  read-to-close for responses; whole bodies up to `BodyBytes`.
- Go's parsing rules, including the request-smuggling defences: a `Content-Length` repeated with
  different values or with `Transfer-Encoding`, `Transfer-Encoding` other than `chunked`, bad chunk
  sizes, header names and values with invalid bytes, missing `Host` on HTTP/1.1 requests,
  obsolete line folding; errors carry Go's texts.
- `func StatusText(code int) string`.

## Step 3: client and server over a stream

- `type ClientConn`; `func NewClientConn(rw io.ReadWriter, lim Limits) *ClientConn`;
  `func (*ClientConn) Do(req *Request) (*Response, error)`: one exchange at a time, keep-alive
  across calls on the same stream, `Connection: close` honoured.
- `type Handler interface { Serve(req *Request) *Response }`;
  `func ServeConn(rw io.ReadWriter, h Handler, lim Limits) error`: requests in order until the
  peer closes or asks to; a malformed request gets Go's `400` reply. A handler returns its
  response (no streaming writer in W30).

## Checks (as W28 checked TLS)

- `test-std-http.py`: requests and responses (generated, and a hostile list taken from Go's
  `net/http` tests and smuggling cases) parsed and written by S-Go and by Go's `net/http`; the
  results, including error texts, must be identical.
- The client against Go's `net/http` server, the server against Go's client, and HTTPS: the
  client through `std/crypto/tls` against Go's HTTPS server; all on loopback.
- Conformance fixtures for the API and the refusals; package tests.

## Examples

- `sgo/examples/httpserver` moved onto `std/net/http` (its toy `http` package removed).
- `sgo/examples/https`: fetch over TLS with the pinned roots; in CI against a loopback Go HTTPS
  server with a test CA; by hand against a public site.

## Not in W30

HTTP/2, an HTTPS server (no TLS server yet), streaming bodies, redirects, cookies, proxies,
connection pools. A spec minor version (0.25.0) at the freeze.
