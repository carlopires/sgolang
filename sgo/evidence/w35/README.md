# W35 evidence: bounded network grant patterns and UDP `*sgo.PacketConn`

Spec 0.30.0 (D215–D216). Branch `w35`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with cross-compile checks for `darwin/arm64`, `linux/amd64`, and `linux/arm64`.

## What changed

- **Bounded network grant patterns & local socket addresses** (`SGO-NET-002` v6, `SGO-NET-003` v4, `SGO-AUTH-002` v5, D215):
  - Added port wildcard `*` (`IP:*`, `CIDR:*`, and connect-only `HOST:*`, `*.DOMAIN:*`, `*:*`), allowing ephemeral `:0` binding on `Listen` and `ListenUDP`.
  - Added canonical CIDR prefix grants (`A.B.C.D/BITS:PORT|*`, `[IP6/BITS]:PORT|*`) with compile/link rejection (`SGO_E_USAGE`) of non-zero host bits.
  - Added connect-only wildcard host grants (`*.DOMAIN:PORT|*` for strict proper subdomains, `*:PORT|*` for any canonical host name), resolved strictly through `Dialer.Resolve` (returning bare canonical IPs when matched only by wildcard-port entries).
  - Enforced strict subsumption attenuation in `root.Dialer(endpoints)` so broad `sgo.mod` grants can be narrowed per task/subsystem without widening authority.
  - Added `(*sgo.Listener).Addr() (string, error)` and `(*sgo.Conn).LocalAddr() (string, error)` in both production and deterministic `sgo lab`.
- **UDP datagrams (`*sgo.PacketConn`)** (`SGO-NET-005`, `SGO-RES-001` v5, `SGO-RES-002` v6, D216):
  - Added `grant listen udp:<endpoint>` and `grant connect udp:<endpoint>` in `sgo.mod` with strict TCP/UDP isolation.
  - Added `*sgo.PacketConn` as a built-in scoped resource (`sgoResKind`, `sgoHandleTypes`, `builtinHandles` `[6]any`, `MoveTo`, `sgo.Go` promotion).
  - Added `root.ListenUDP`, `n.ListenUDP`, `root.DialUDP`, `n.DialUDP`, `(*sgo.Dialer).DialUDP`, `ReadFrom`, `WriteTo`, `LocalAddr`, `PeerAddr`, `Close`, `MoveTo`, with `IPV6_V6ONLY=1` on IPv6 sockets, Linux `sendto`/`recvfrom` syscalls, Darwin `arm64` libc trampolines, full netpoll cancellation, and a deterministic in-memory `sgo lab` UDP fabric (`sgoFakePacketConn`).
- **Tests & fixtures**: 10 new conformance fixtures (`net-grant-patterns`, `net-grant-cidr-bad`, `net-grant-wildcard-listen-host`, `net-grant-host-wildcard`, `net-grant-wildcard-apex-denied`, `net-udp-echo`, `lab-net-udp-echo`, `net-udp-undeclared-send`, `net-udp-tcp-isolation`, `res-packetconn-escape`), `TestSGoGrantPatterns` & `TestSGoNetUDP` in `src/runtime/`, and `sgo/scripts/test-udp.py` wired into `.github/workflows/sgo-w00.yml` and `sgo/scripts/ec2.sh`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/runtime-lane.sh` | `TestSGoParseAddr`, `TestSGoGrantPatterns`, `TestSGoNet`, `TestSGoNetUDP`, `TestSGoNetUnix` + full `TestSGo|TestAPI` + `-race`: pass |
| `sgo/scripts/test-udp.py` | Go `net.DialUDP` ↔ S-Go `ListenUDP` (IPv4 normal/0-byte/1200B + IPv6 same-port `IPV6_V6ONLY`); Go `net.ListenUDP` ↔ S-Go `DialUDP`, attenuated `Dialer.DialUDP`, and `sgo.Go` `*sgo.PacketConn` promotion: ok |
| `sgo/scripts/conformance.py run` | 840 passed, 0 failed of 840 (incl. 10 new W35 cases, 16-seed lab sweeps) |
| Cross-compile targets | `darwin/arm64`, `linux/amd64`, `linux/arm64` build cleanly (incl. Darwin `libc_sendto`/`libc_recvfrom` trampolines) |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate`) | All 46 gate steps (`spec-tool`, `inventory-check`, `tcb-manifest`, `std-manifest`, `std-api-check`, `generated-twin`, `adoption-check`, `policy-report`, `license-audit`, `guarantee-check`, `lock-alloc`, `res-kind`, `conformance`, `test-std*`, `test-http-live`, `test-std-ws`, `test-tls-server`, `test-udp`, `test-examples`, `test-lab`, `test-modules`, `test-flags`, `test-tcb`, `test-identity`, `test-mutations`, `legacy-audit`, `test-negative`, `test-x10`, `test-cli`, `native-lowering`, `map-lowering`, `test-tls`, `test-std-pem`, `test-std-crypto`, `runtime-lane`, `runtime-race`, `host-trust`, `clean-tree`) pass |
