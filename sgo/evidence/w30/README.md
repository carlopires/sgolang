# W30 evidence: HTTP/1.1 in the standard library

Spec 0.25.0 (D203). Branch `w30`; state: complete on darwin/arm64, linux/amd64 and linux/arm64.

## What changed

- **`std/bufio`** (SGO-STD-033): a buffered reader over any `std/io` stream: lines, exact counts,
  peeking.
- **`std/net/http` messages** (SGO-STD-034): requests and responses read and written with the
  rules and error texts of Go net/http and net/textproto, including the request-smuggling
  defences (conflicting `Content-Length`, transfer codings other than `chunked`, chunk syntax and
  sizes, trailer keys, header bytes, `Host`), under explicit `Limits`. Ported from Go 1.26.
- **Server and client in the S-Go shape** (SGO-STD-034): `Serve` accepts into its own nursery and
  serves each connection in its own task with its own copy of the handler (`sgo.Copy`: connections
  share no mutable memory); every request read and every handler call runs in a `CancelAfter`
  scope; a refused request is answered as the Go server answers it and ends that connection only;
  shutdown is the cancellation of the scope of the caller. `ClientConn.Do` is one exchange in a
  `CancelAfter` scope.
- **Examples**: `httpserver` moved onto `std/net/http` (its toy `http` package removed); `https`
  is new: a page fetched over TLS 1.3 with the pinned Mozilla roots, resolve, dial, handshake and
  exchange in one scope with a deadline that owns the connection.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/test-std-http.py` | 97 requests and responses (ordinary, and hostile after the tests of Go net/http) read by S-Go and by Go: identical results and error texts; the 44 that S-Go writes back read identically in both and keep status, method, target, host and body (a writer that drops bodies fails 5 cases) |
| `sgo/scripts/test-http-live.py` | the S-Go client against the Go server over HTTP and HTTPS (11 exchanges); the Go client against the S-Go server (connection reuse, `Content-Length`, chunked and `100-continue` uploads, `HEAD`, refusals, shutdown through a channel; 15 lines); `examples/https/fetch` against the Go HTTPS server (success, and the Go error text for a certificate without the dialed IP) |
| `httpserver` example | run, tests (refusals with the answers of the Go server, 100-continue, keep-alive, deadlines, idle close, shutdown with a connection open, restart), lab sweep 64/64 |
| `https` example | by hand: `https://example.com/: 200 OK, 577 bytes, title Example Domain` |
| fixture `std-http-messages` | keep-alive and chunked requests, a smuggling attempt refused 400, a header over the limit refused 431, a response written and read back |
| all local gates | 31/31 on `5ae57dd135`, and 31/31 on the freeze `b3b01582d6` |

Found by the checks and fixed before the freeze: `fixTrailer` was not ported (test-std-http);
header values were not trimmed at the end as textproto does (the fixture); a header name that
cannot be written was an error where Go skips it.

## Linux

Main at 967c7ad755: sgo-w00 run 49689943355 green on linux/amd64 and linux/arm64 (conformance,
all check scripts, test-std-http, test-http-live, the examples, reference and stage-0 builds);
sgo-spec run 49689943380 green; sgo-runtime run 49690046432 green (runtime lane, race lane).

The first sgo-spec run on main (49685569016, at the freeze b3b01582d6) failed license-audit: four
std/net/http ports named several upstream files in their "Ported from" line, so they were not
recognised as ports, and gen-http-isprint.py contained the phrase and was taken for one.
967c7ad755 fixes the headers; quote.sgo is unchanged. The local gates mirror sgo-w00 only; the
sgo-spec steps are now run locally before a freeze too.

## Not done

HTTP/2, an HTTPS server (no TLS server yet), streaming bodies, redirects, cookies, proxies and
connection pools (D203). Responses carry no `Date` header: the server holds no clock.
