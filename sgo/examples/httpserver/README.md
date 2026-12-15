# httpserver

A small HTTP/1.1 site served and driven with `std/net/http` (W23; moved onto the standard
library in W30, D203), in two packages:

| Package | Role |
|---|---|
| `server` | `server.Site`, an `http.Handler`: `/hello`, `/echo/X`, `/slow`, `/fail`, else 404 |
| `client` | `client.Transcript` over a keep-alive `http.ClientConn`, and `client.Demo` |

`main` listens on `unix:http.sock` into a nursery (`n.Listen`, so the listener is released with
the nursery), runs `http.Serve` there, and runs `client.Demo` against it: one client sends
garbage, one stays idle, and one makes keep-alive requests. Then it shuts the server down with
one `Cancel` of the nursery while the keep-alive connection is still open. Nothing the server
started can outlive it.

    sgo run .                 # prints expected.txt
    sgo test ./...            # keep-alive and deadline, refusals, 100-continue, idle shutdown,
                              # restart
    sgo lab sweep -seeds 0..63 -expect expected.txt .

What it shows:

- **The S-Go shape of a server.** `http.Serve` accepts into its own nursery, so every connection
  is a resource of the server scope, and serves each in its own task. Each request read runs in a
  scope with `CancelAfter(ReadTimeoutMs)`, so an idle or trickling client is closed while the
  others are served; each handler call runs in a scope with `CancelAfter(HandlerTimeoutMs)`.
- **A connection failure belongs to that connection, not to the server.** A refused request is
  answered as Go answers it (400, 413, 417, 431, 501, 505) and closes its connection only; a
  handler error is answered 500 and closes its connection. Only the listener failing, or the
  scope being cancelled, ends `Serve`.
- **No shared mutable state.** Each connection gets its own copy of the handler (`sgo.Copy`):
  state that connections must share goes through channels.
- **Deadlines as scopes in the handler too.** `/slow` runs an hour of work in a scope of
  `SlowLimitMs` and answers `504` when the deadline passes; the handler gets its task for this.
- **Shutdown is scope exit.** The server keeps no list of connections to close: the nursery that
  accepted them releases them when it ends.
- **The client is one exchange at a time, in a deadline scope.** After a `Connection: close` or
  an error, the `ClientConn` refuses further requests: `/hello` after `/fail` is refused by the
  client, not sent.
