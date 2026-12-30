// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

package runtime_test

import (
	"runtime"
	"strings"
	"testing"
)

// waitNetWaiters yields until n tasks wait on sockets.
func waitNetWaiters(t *testing.T, n int) {
	for i := 0; runtime.SGoNetWaiters() != n; i++ {
		if i > 1_000_000 {
			t.Fatalf("%d socket waiters, want %d", runtime.SGoNetWaiters(), n)
		}
		runtime.Gosched()
	}
}

// TestSGoNet: TCP on the poller (D55–D57): echo, EOF, refused connections, writes larger than the
// socket buffers, and cancellation of Accept, Read and Write waits, after which the handles work.
func TestSGoNet(t *testing.T) {
	root(t, func() {
		l, port, k := runtime.SGoListen(0)
		if k != "" {
			t.Fatalf("listen: %s", k)
		}
		// Echo: a child connects and writes; the root accepts and reads to EOF.
		big := strings.Repeat("0123456789", 300_000) // 3 MB: blocks on full socket buffers
		s := mustOpen(t)
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			c, k := runtime.SGoConnect(port)
			if k != "" {
				t.Errorf("connect: %s", k)
				return nil
			}
			if n, k := runtime.SGoConnWrite(c, big); n != len(big) || k != "" {
				t.Errorf("write: %d %s", n, k)
			}
			runtime.SGoHandleClose(c)
			return nil
		})
		c, k := runtime.SGoAccept(l)
		if k != "" {
			t.Fatalf("accept: %s", k)
		}
		var got strings.Builder
		for {
			s, k := runtime.SGoConnRead(c, 1<<16)
			if k == "EOF" {
				break
			}
			if k != "" {
				t.Fatalf("read: %s", k)
			}
			got.WriteString(s)
		}
		mustJoin(t, s)
		runtime.SGoHandleClose(c)
		if got.String() != big {
			t.Fatalf("read %d bytes, want %d", got.Len(), len(big))
		}

		// A port nobody listens on refuses.
		l2, p2, _ := runtime.SGoListen(0)
		runtime.SGoHandleClose(l2)
		if _, k := runtime.SGoConnect(p2); k != "ConnectionRefused" {
			t.Errorf("connect to a closed port: %q", k)
		}

		// Cancellation ends an Accept wait; the listener then accepts again.
		s = mustOpen(t)
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			if _, k := runtime.SGoAccept(l); k != "Cancelled" {
				t.Errorf("accept under cancellation: %q", k)
			}
			return nil
		})
		waitNetWaiters(t, 1)
		runtime.SGoCancel(s)
		runtime.SGoJoin(s)
		cl, k1 := runtime.SGoConnect(port)
		sv, k2 := runtime.SGoAccept(l)
		if k1 != "" || k2 != "" {
			t.Fatalf("after a cancelled accept: %q %q", k1, k2)
		}
		// PeerAddr (D204): client sees listener endpoint, server sees loopback ephemeral port.
		if pa, pk := runtime.SGoPeerAddr(cl); pk != "" || !strings.HasPrefix(pa, "127.0.0.1:") {
			t.Errorf("client PeerAddr: %q %q", pa, pk)
		}
		if pa, pk := runtime.SGoPeerAddr(sv); pk != "" || !strings.HasPrefix(pa, "127.0.0.1:") {
			t.Errorf("server PeerAddr: %q %q", pa, pk)
		}

		// Cancellation ends a Read wait and a Write wait (with its progress); the connection works
		// afterwards.
		s = mustOpen(t)
		var wrote int
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			if _, k := runtime.SGoConnRead(sv, 10); k != "Cancelled" {
				t.Errorf("read under cancellation: %q", k)
			}
			return nil
		})
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			n, k := runtime.SGoConnWrite(sv, big+big+big) // nobody reads cl: blocks
			if k != "Cancelled" || n <= 0 || n >= 3*len(big) {
				t.Errorf("write under cancellation: %d %q", n, k)
			}
			wrote = n
			return nil
		})
		waitNetWaiters(t, 2)
		runtime.SGoCancel(s)
		runtime.SGoJoin(s)
		// Drain what was written, then the connection still carries data.
		for n := 0; n < wrote; {
			s, k := runtime.SGoConnRead(cl, 1<<20)
			if k != "" {
				t.Fatalf("drain: %s", k)
			}
			n += len(s)
		}
		if n, k := runtime.SGoConnWrite(cl, "ok"); n != 2 || k != "" {
			t.Fatalf("write after cancellation: %d %s", n, k)
		}
		if s, k := runtime.SGoConnRead(sv, 10); s != "ok" || k != "" {
			t.Fatalf("read after cancellation: %q %s", s, k)
		}

		for _, h := range []*runtime.SGoHandle{cl, sv, l} {
			if k := runtime.SGoHandleClose(h); k != "" {
				t.Errorf("close: %s", k)
			}
		}
		if runtime.SGoNetWaiters() != 0 {
			t.Error("socket waiters left")
		}
	})
}

// TestSGoNetUDP tests UDP PacketConn (D216) and Listener.Addr / Conn.LocalAddr (D215): IPv4
// round-trip, 0-byte datagram, DialUDP connected socket, cancellation of blocked ReadFrom wait,
// and recovery after cancellation.
func TestSGoNetUDP(t *testing.T) {
	root(t, func() {
		// Listener.Addr and Conn.LocalAddr on TCP.
		tl, port, k := runtime.SGoListen(0)
		if k != "" {
			t.Fatalf("tcp listen: %s", k)
		}
		la, lk := runtime.SGoListenerAddr(tl)
		if lk != "" || !strings.HasPrefix(la, "127.0.0.1:") {
			t.Fatalf("Listener.Addr: %q %q", la, lk)
		}
		tc, k1 := runtime.SGoConnect(port)
		ts, k2 := runtime.SGoAccept(tl)
		if k1 != "" || k2 != "" {
			t.Fatalf("tcp connect/accept: %q %q", k1, k2)
		}
		if cla, ck := runtime.SGoConnLocalAddr(tc); ck != "" || !strings.HasPrefix(cla, "127.0.0.1:") {
			t.Errorf("client Conn.LocalAddr: %q %q", cla, ck)
		}
		if sla, sk := runtime.SGoConnLocalAddr(ts); sk != "" || sla != la {
			t.Errorf("server Conn.LocalAddr: %q %q, want %q", sla, sk, la)
		}
		runtime.SGoHandleClose(tc)
		runtime.SGoHandleClose(ts)
		runtime.SGoHandleClose(tl)

		// UDP ListenUDP + DialUDP echo (normal and 0-byte datagram).
		srv, srvAddr, k := runtime.SGoListenUDP("127.0.0.1:0")
		if k != "" {
			t.Fatalf("ListenUDP: %s", k)
		}
		if _, pk := runtime.SGoUDPPeerAddr(srv); pk != "Unsupported" {
			t.Errorf("unconnected PeerAddr: %q, want Unsupported", pk)
		}
		cli, k := runtime.SGoDialUDP(srvAddr)
		if k != "" {
			t.Fatalf("DialUDP: %s", k)
		}
		if pa, pk := runtime.SGoUDPPeerAddr(cli); pk != "" || pa != srvAddr {
			t.Errorf("connected PeerAddr: %q %q, want %q", pa, pk, srvAddr)
		}
		cliAddr, ck := runtime.SGoUDPLocalAddr(cli)
		if ck != "" || !strings.HasPrefix(cliAddr, "127.0.0.1:") {
			t.Fatalf("client LocalAddr: %q %q", cliAddr, ck)
		}

		for _, payload := range []string{"hello-udp", ""} {
			if n, wk := runtime.SGoUDPWriteTo(cli, payload, srvAddr); wk != "" || n != len(payload) {
				t.Fatalf("client WriteTo(%q): %d %q", payload, n, wk)
			}
			got, from, rk := runtime.SGoUDPReadFrom(srv, 64)
			if rk != "" || got != payload || from != cliAddr {
				t.Fatalf("server ReadFrom: got=%q from=%q err=%q, want %q from %q", got, from, rk, payload, cliAddr)
			}
			reply := "re:" + got
			if n, wk := runtime.SGoUDPWriteTo(srv, reply, from); wk != "" || n != len(reply) {
				t.Fatalf("server WriteTo: %d %q", n, wk)
			}
			got2, from2, rk2 := runtime.SGoUDPReadFrom(cli, 64)
			if rk2 != "" || got2 != reply || from2 != srvAddr {
				t.Fatalf("client ReadFrom: got=%q from=%q err=%q, want %q from %q", got2, from2, rk2, reply, srvAddr)
			}
		}

		// Cancellation ends a blocked ReadFrom wait; socket remains usable afterwards.
		s := mustOpen(t)
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			if _, _, rk := runtime.SGoUDPReadFrom(srv, 64); rk != "Cancelled" {
				t.Errorf("ReadFrom under cancellation: %q", rk)
			}
			return nil
		})
		waitNetWaiters(t, 1)
		runtime.SGoCancel(s)
		runtime.SGoJoin(s)
		if runtime.SGoNetWaiters() != 0 {
			t.Errorf("socket waiters left after cancel: %d", runtime.SGoNetWaiters())
		}
		if _, wk := runtime.SGoUDPWriteTo(cli, "after-cancel", srvAddr); wk != "" {
			t.Fatalf("WriteTo after cancel: %q", wk)
		}
		if got, _, rk := runtime.SGoUDPReadFrom(srv, 64); rk != "" || got != "after-cancel" {
			t.Fatalf("ReadFrom after cancel: %q %q", got, rk)
		}

		for _, h := range []*runtime.SGoHandle{cli, srv} {
			if ck := runtime.SGoHandleClose(h); ck != "" {
				t.Errorf("close udp: %s", ck)
			}
		}
		if runtime.SGoNetWaiters() != 0 {
			t.Error("socket waiters left after UDP close")
		}
	})
}
