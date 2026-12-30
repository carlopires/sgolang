# W35 plan — Bounded network grant patterns and UDP `*sgo.PacketConn` (spec 0.30.0)

Decisions: D215, D216. Branch: `w35`.

## Goals

Enable real-world server/proxy/ACME workloads (including `unweb`) and lay the exact network transport foundation for pure-S-Go QUIC and HTTP/3 in W36, without compromising default-deny, structured concurrency (`nursery`), scoped resources (`SGO-RES-*`), or deterministic `sgo lab` replay:

1. **Bounded network grant patterns & local socket addresses (`D215`, `SGO-NET-002` v6, `SGO-NET-003` v4):**
   - Port wildcard `*` (`127.0.0.1:*`, `[::1]:*`, `example.com:*`, `*:443`, `*:*`, etc.) with ephemeral port `:0` allowed on `Listen` / `ListenUDP` when `*` is granted.
   - Canonical CIDR prefixes (`10.0.0.0/8:*`, `127.0.0.0/8:8080`, `[fd00::/8]:*`, `0.0.0.0/0:443`, `[::/0]:443`), rejecting non-zero host bits (`SGO_E_USAGE`).
   - Wildcard host names (`*.example.com:443`, `*:443`, `*:*`) on `connect` only, resolved strictly through `Dialer.Resolve`.
   - Strict subsumption check in `root.Dialer(endpoints)` so root can attenuate broad `sgo.mod` grants down to operator-configured endpoints or narrower prefixes.
   - `(*sgo.Listener).Addr() (string, error)` and `(*sgo.Conn).LocalAddr() (string, error)`.

2. **UDP datagrams (`D216`, `SGO-NET-005`, `SGO-RES-001` v5, `SGO-RES-002` v6):**
   - `grant listen udp:<endpoint>` and `grant connect udp:<endpoint>` in `sgo.mod` with strict TCP/UDP isolation.
   - Built-in scoped resource `*sgo.PacketConn` (`sgoResKind`, `sgoHandleTypes`, `builtinHandles` `[6]any`, `MoveTo`, `sgo.Go` promotion).
   - `root.ListenUDP`, `n.ListenUDP`, `root.DialUDP`, `n.DialUDP`, `(*sgo.Dialer).DialUDP`, `ReadFrom`, `WriteTo`, `LocalAddr`, `PeerAddr`, `Close`, `MoveTo`.
   - Linux (`amd64`/`arm64`) `sendto`/`recvfrom` syscalls and Darwin (`arm64`) libc trampolines, `IPV6_V6ONLY=1` on IPv6 UDP sockets, full netpoll cancellation.
   - Deterministic `sgo lab` in-memory UDP fabric (`sgoFakePacketConn`) with repeat & replay.

3. **Verification:**
   - Runtime unit tests (`src/runtime/sgo_net_test.go`), conformance fixtures (positive + negative + lab repeat/replay + resource escape), Go interop script (`sgo/scripts/test-udp.py`), and full 46-step EC2 spot gate (`sgo/scripts/ec2.sh gate --image`).
