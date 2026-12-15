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
- `type Limits` (`HeaderBytes`, `BodyBytes`, and for step 3 `ReadTimeoutMs`, `HandlerTimeoutMs`,
  `TimeoutMs`): every read has explicit limits.
- `func ReadRequest(r *bufio.Reader, lim Limits) (*Request, error)`;
  `func ReadResponse(r *bufio.Reader, method string, lim Limits) (*Response, error)`;
  `func (*Request) Write(w io.Writer) error`; `func (*Response) Write(w io.Writer) error`.
- Bodies: `Content-Length`, chunked (trailers read and dropped, as Go's client does by default),
  read-to-close for responses; whole bodies up to `BodyBytes`.
- Go's parsing rules, including the request-smuggling defences. Refused: a `Content-Length`
  repeated with different values, `Transfer-Encoding` other than `chunked`, bad chunk sizes, header
  names and values with invalid bytes, a missing or repeated `Host` on HTTP/1.1 requests. Handled as
  Go does (RFC 9112): with `Transfer-Encoding: chunked`, a `Content-Length` is dropped, not refused;
  obsolete line folding is joined with a space. Errors carry Go's texts.
- `func StatusText(code int) string`.

## Step 3: client and server, the S-Go way

The shapes follow `sgo/examples/happyeyeballs` and `sgo/examples/httpserver`: every concurrent
part lives in a nursery, every exit cancels it, resources belong to the nursery that accepted or
dialed them, deadlines are scopes, and errors propagate with `check`.

- **Server.** `func Serve(task *sgo.Context, l *sgo.Listener, h Handler, lim Limits) error`.
  - It accepts into its own nursery (`l.Accept(m)`), so every connection is a resource of the
    server's scope, and spawns one child task per connection.
  - A connection's failure is that connection's: a malformed or oversized request is answered
    (`400`, `413`, `431`) and closes that connection only; the child returns nil. Only an error
    that means the server itself is broken leaves a child and ends the server.
  - Each request read runs in a scope with `CancelAfter(lim.ReadTimeoutMs)`, so an idle or
    trickling client is closed while the others are served; each handler call runs in a scope
    with `CancelAfter(lim.HandlerTimeoutMs)`.
  - Shutdown is the cancellation of the caller's scope: the package keeps no list of connections,
    and none outlives `Serve`.
  - `func ServeConn(task *sgo.Context, rw io.ReadWriter, h Handler, lim Limits) error` serves one
    stream (the per-connection loop `Serve` runs), for streams the program accepted itself.
- **Handler.** `type Handler interface { ServeHTTP(task *sgo.Context, req *Request) (*Response, error) }`.
  The handler gets its task, so it can open its own nurseries, deadlines and calls. A handler
  error is answered `500` and closes the connection; it is not the server's failure.
- **Client.** `type ClientConn`; `func NewClientConn(rw io.ReadWriter, lim Limits) *ClientConn`;
  `func (*ClientConn) Do(task *sgo.Context, req *Request) (*Response, error)`: one exchange at a
  time in a scope with `CancelAfter(lim.TimeoutMs)`, so a timeout is a cancellation; keep-alive
  across calls on the same stream; `Connection: close` honoured. The program dials (plain, or
  through `tls.Client`); several requests at once are several connections in the program's
  nursery, as `he.Connect` races its attempts.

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
