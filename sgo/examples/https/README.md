# https

Fetch a page over HTTPS with the standard library alone (W30, D203): `std/crypto/tls` for TLS 1.3,
`std/crypto/x509/roots` for the pinned Mozilla roots, and `std/net/http` for the exchange.

    sgo run .        # needs the network: prints the status and title of https://example.com/
    sgo test ./...   # the URL parser

`main` reads the wall clock (the time certificates are checked at) and calls `fetch.Fetch`, which
does everything in one scope:

    nursery (s) {
        s.CancelAfter(timeoutMs)
        c := check connect(s, u.Host, u.Port) // a resource of s: closed when the scope ends
        t := check tls.Client(c, root.Entropy(), cfg)
        cc := http.NewClientConn(t, http.DefaultLimits())
        resp := check cc.Do(root, req)
        ...
    }

What it shows:

- **One deadline for the whole fetch.** Resolving, dialing, the handshake and the exchange run in
  one scope with `CancelAfter`: a slow step anywhere is a cancellation, not a hang.
- **The connection belongs to the scope.** It is dialed into the scope, so it is closed when
  `Fetch` returns, by success, error or deadline; nothing leaks.
- **Authority is explicit.** `sgo.mod` grants `connect example.com:443`, `entropy` (TLS key
  shares) and `wallclock`; the program can reach nothing else. A host name is dialed only after
  the dialer resolves it, so the name in the grant is the name checked.
- **Trust is pinned.** `roots.Mozilla()` is the root set of Go `x509roots/fallback` at a pinned
  version (D201), not whatever the host has installed.
- **Sequential fallback.** `connect` tries the IPv4 addresses, then the IPv6 ones, in turn;
  `sgo/examples/happyeyeballs` shows the racing version (RFC 8305).

CI cannot reach example.com: `sgo/scripts/test-http-live.py` runs package `fetch` against a Go
HTTPS server on loopback with a test CA, and checks that a certificate without the dialed name
is refused with the error text of Go.
