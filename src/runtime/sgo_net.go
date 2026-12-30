// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// TCP handles of the S-Go network adapters (W09, D55–D57): non-blocking sockets on the runtime's
// network poller. A task waiting for readiness is registered in sgoNetWaiters under sgoSleepLock;
// cancellation of a linked scope (sgoWakeCancelled) marks the record and sets the poller deadline
// of the waited direction to the past, which ends the wait. The waiter then restores the deadline
// and returns Cancelled with the progress so far. Address checking against the grants is the
// sgo package's (D57); the runtime connects to and listens on the exact endpoints it is given.

package runtime

import (
	"internal/runtime/atomic"
	"unsafe"
)

// sgoNetWait is the wait record of one task waiting for readiness on a socket.
type sgoNetWait struct {
	task       *sgoTask
	pd         *pollDesc
	mode       int
	state      atomic.Uint32 // 0 waiting, 2 cancellation marked it, 3 its deadline is set
	prev, next *sgoNetWait   // in sgoNetWaiters, under sgoSleepLock
	wake       *sgoNetWait   // wake list of sgoWakeCancelled
}

var sgoNetWaiters *sgoNetWait

// sgoNetWakeCancelled marks the waiters whose task is now cancelled; the caller holds
// sgoSleepLock and calls sgoNetWakeAll on the result after releasing it.
func sgoNetWakeCancelled() (wake *sgoNetWait) {
	for r := sgoNetWaiters; r != nil; r = r.next {
		if sgoOuterCancelled(r.task) != nil && r.state.CompareAndSwap(0, 2) {
			r.wake, wake = wake, r
		}
	}
	return wake
}

func sgoNetWakeAll(wake *sgoNetWait) {
	for wake != nil {
		r := wake
		wake, r.wake = r.wake, nil
		poll_runtime_pollSetDeadline(r.pd, -1, r.mode)
		r.state.Store(3)
	}
}

// sgoNetAwait waits until h's socket is ready in mode ('r' or 'w'), or the task is cancelled.
func sgoNetAwait(h *sgoHandle, mode int) *sgoIOErr {
	t := sgoCurrent()
	// The poller has one waiter per descriptor and direction ("double wait" otherwise): tasks
	// sharing a handle, such as several workers accepting on one lent listener, take turns. A task
	// that finds the turn taken sleeps briefly, as a cancellation point, and its caller retries the
	// operation (which, still not ready, comes back here).
	turn := &h.awaitR
	if mode == 'w' {
		turn = &h.awaitW
	}
	if !turn.CompareAndSwap(0, 1) {
		if err := sgoSleepFor(t, 1); err != nil {
			return &sgoIOErr{"Cancelled", 0}
		}
		return nil
	}
	defer turn.Store(0)
	r := &sgoNetWait{task: t, pd: h.pd, mode: mode}
	lock(&sgoSleepLock)
	if sgoOuterCancelled(t) != nil {
		unlock(&sgoSleepLock)
		return &sgoIOErr{"Cancelled", 0}
	}
	r.next = sgoNetWaiters
	if sgoNetWaiters != nil {
		sgoNetWaiters.prev = r
	}
	sgoNetWaiters = r
	unlock(&sgoSleepLock)
	res := poll_runtime_pollWait(h.pd, mode)
	lock(&sgoSleepLock)
	if r.prev != nil {
		r.prev.next = r.next
	} else {
		sgoNetWaiters = r.next
	}
	if r.next != nil {
		r.next.prev = r.prev
	}
	unlock(&sgoSleepLock)
	if r.state.Load() != 0 {
		// The canceller sets the deadline after releasing the lock: wait until it has, so that
		// the reset below is the last word and a later wait on h is not ended by it.
		for r.state.Load() != 3 {
			osyield()
		}
		poll_runtime_pollSetDeadline(h.pd, 0, mode)
		return &sgoIOErr{"Cancelled", 0}
	}
	switch res {
	case pollNoError:
		return nil
	case pollErrClosing:
		return &sgoIOErr{"HandleClosed", 0}
	}
	return &sgoIOErr{"IOError", 0}
}

// sgoNetErrKind is the S-Go error kind of a negated socket errno.
func sgoNetErrKind(r int32) string {
	switch -r {
	case sgoECONNREFUSED:
		return "ConnectionRefused"
	case sgoECONNRESET, sgoEPIPE:
		return "ConnectionReset"
	case sgoEADDRINUSE:
		return "AddressInUse"
	case sgoENETUNREACH, sgoEHOSTUNREACH:
		return "Unreachable"
	case sgoETIMEDOUT:
		return "TimedOut"
	}
	return "IOError"
}

// sgoNetHandle registers fd with the poller and makes it a handle of the calling task.
func sgoNetHandle(kind uint8, fd int32, name string) (*sgoHandle, *sgoIOErr) {
	netpollGenericInit()
	pd, errno := poll_runtime_pollOpen(uintptr(fd))
	if errno != 0 {
		sgoCloseFD(fd)
		return nil, &sgoIOErr{"IOError", 0}
	}
	h := sgoHandleNew(kind, fd, name)
	h.pd = pd
	return h, nil
}

// sgoSockaddrBuf holds a sockaddr_un, sockaddr_in, or sockaddr_in6.
type sgoSockaddrBuf [112]byte

// sgoNetConnect connects to the endpoint of g.
func sgoNetConnect(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	if g.err != "" {
		return nil, &sgoIOErr{g.err, 0}
	}
	if err := sgoTaskCancellation(sgoCurrent()); err != nil {
		return nil, &sgoIOErr{"Cancelled", 0}
	}
	fd := sgoSocket(g)
	if fd < 0 {
		return nil, &sgoIOErr{sgoNetErrKind(fd), 0}
	}
	h, e := sgoNetHandle(sgoHConn, fd, g.addr)
	if e != nil {
		return nil, e
	}
	h.unix = g.unix
	sa := new(sgoSockaddrBuf)
	n := sgoSockaddr(sa, g)
	r := sgoConnectSys(fd, sa, n)
	for r == -sgoEINTR {
		r = sgoConnectSys(fd, sa, n)
	}
	if r == -sgoEINPROGRESS {
		h.ops.Add(1)
		e = sgoNetAwait(h, 'w')
		h.ops.Add(-1)
		if e == nil {
			v, gr := sgoGetsockoptInt(fd, sgoSOL_SOCKET, sgoSO_ERROR)
			r = -v
			if gr < 0 {
				r = gr
			}
		}
	}
	if e == nil && r < 0 {
		e = &sgoIOErr{sgoNetErrKind(r), 0}
	}
	if e != nil {
		sgoHandleFree(h)
		return nil, e
	}
	return h, nil
}

// sgoNetListen listens on the endpoint of g; IP port 0 binds a free port (sgoNetPort reports it).
// A Unix endpoint's path is freed first if it names a socket (a stale one), never any other file
// (D60); the listener removes its socket file when it closes, if the path still names it.
func sgoNetListen(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	if g.err != "" {
		return nil, &sgoIOErr{g.err, 0}
	}
	var path *byte
	if g.unix {
		if g.app { // the application's runtime directory, created on first listen (D182)
			for i := 1; i < len(g.path); i++ {
				if g.path[i] == '/' {
					sgoMkdirat(sgoAT_FDCWD, sgoCString(g.path[:i]), 0o700)
				}
			}
		}
		path = sgoCString(g.path)
		var st sgoStatBuf
		if sgoFstatat(sgoAT_FDCWD, path, &st, sgoAT_SYMLINK_NOFOLLOW) == 0 {
			if sgoStatMode(&st)&0xF000 != 0xC000 {
				return nil, &sgoIOErr{"AddressInUse", 0}
			}
			sgoUnlinkat(sgoAT_FDCWD, path, 0)
		}
	}
	fd := sgoSocket(g)
	if fd < 0 {
		return nil, &sgoIOErr{sgoNetErrKind(fd), 0}
	}
	if !g.unix {
		sgoSetsockoptInt(fd, sgoSOL_SOCKET, sgoSO_REUSEADDR, 1)
	}
	sa := new(sgoSockaddrBuf)
	n := sgoSockaddr(sa, g)
	r := sgoBind(fd, sa, n)
	if r == 0 {
		r = sgoListenSys(fd, 128)
	}
	if r < 0 {
		sgoCloseFD(fd)
		return nil, &sgoIOErr{sgoNetErrKind(r), 0}
	}
	h, e := sgoNetHandle(sgoHListener, fd, g.addr)
	if e == nil {
		h.unix = g.unix
	}
	if e == nil && g.unix {
		var st sgoStatBuf
		if sgoFstatat(sgoAT_FDCWD, path, &st, sgoAT_SYMLINK_NOFOLLOW) == 0 {
			dev, ino, _, _ := sgoStatID(&st)
			h.sockPath, h.sockID = path, sgoFileID{dev, ino}
		}
	}
	return h, e
}

// sgoNetUnlinkSocket removes the socket file of a closing Unix listener if its path still names
// the socket the listener created.
func sgoNetUnlinkSocket(h *sgoHandle) {
	var st sgoStatBuf
	if sgoFstatat(sgoAT_FDCWD, h.sockPath, &st, sgoAT_SYMLINK_NOFOLLOW) == 0 {
		if dev, ino, _, _ := sgoStatID(&st); (sgoFileID{dev, ino}) == h.sockID {
			sgoUnlinkat(sgoAT_FDCWD, h.sockPath, 0)
		}
	}
	h.sockPath = nil
}

// sgoDecodePeerSockaddr decodes a sockaddr_in or sockaddr_in6 buffer returned by getpeername,
// unwrapping IPv4-mapped IPv6 addresses to canonical IPv4.
func sgoDecodePeerSockaddr(af byte, b *[28]byte, n uint32) (sgoNetGrant, uint16, int32) {
	var g sgoNetGrant
	port := uint16(b[2])<<8 | uint16(b[3])
	switch af {
	case sgoAF_INET:
		if n < 16 {
			return g, 0, -1
		}
		g.ip[10], g.ip[11] = 0xff, 0xff
		copy(g.ip[12:16], b[4:8])
		return g, port, 0
	case sgoAF_INET6:
		if n < 28 {
			return g, 0, -1
		}
		copy(g.ip[:], b[8:24])
		mapped := g.ip[10] == 0xff && g.ip[11] == 0xff
		for i := 0; i < 10 && mapped; i++ {
			mapped = g.ip[i] == 0
		}
		g.v6 = !mapped
		return g, port, 0
	}
	return g, 0, -1
}

// sgoNetListenerAddr is l.Addr(): the bound canonical IP:PORT or unix:PATH (D215).
func sgoNetListenerAddr(h *sgoHandle) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Listener.Addr"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		sgoLabPoint()
		return h.conn.addr, nil
	}
	if h.unix {
		return h.name, nil
	}
	g, port, r := sgoLocalAddr(h.fd)
	if r < 0 {
		return "", &sgoIOErr{sgoNetErrKind(r), 0}
	}
	return sgoFormatAddr(&g, port), nil
}

// sgoNetConnLocalAddr is c.LocalAddr(): the local canonical IP:PORT on a TCP connection (D215).
func sgoNetConnLocalAddr(h *sgoHandle) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Conn.LocalAddr"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		sgoLabPoint()
		if h.conn.unix {
			return "", &sgoIOErr{kind: "Unsupported"}
		}
		return h.conn.local, nil
	}
	if h.unix {
		return "", &sgoIOErr{kind: "Unsupported"}
	}
	g, port, r := sgoLocalAddr(h.fd)
	if r < 0 {
		return "", &sgoIOErr{sgoNetErrKind(r), 0}
	}
	return sgoFormatAddr(&g, port), nil
}

// sgoMaxUDPBytes is the maximum UDP payload size (65535 - 20 IPv4 hdr - 8 UDP hdr).
const sgoMaxUDPBytes = 65507

// sgoNetListenUDP binds a non-blocking UDP socket at g (port 0 chooses an ephemeral port).
// IPv6 sockets set IPV6_V6ONLY=1 so IPv4 and IPv6 binds on the same port stay independent (D216).
func sgoNetListenUDP(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	fd := sgoSocketType(g, sgoSOCK_DGRAM)
	if fd < 0 {
		return nil, &sgoIOErr{sgoNetErrKind(fd), 0}
	}
	if g.v6 {
		if r := sgoSetsockoptInt(fd, sgoIPPROTO_IPV6, sgoIPV6_V6ONLY, 1); r < 0 {
			sgoCloseFD(fd)
			return nil, &sgoIOErr{sgoNetErrKind(r), 0}
		}
	}
	sa := new(sgoSockaddrBuf)
	n := sgoSockaddr(sa, g)
	if r := sgoBind(fd, sa, n); r < 0 {
		sgoCloseFD(fd)
		return nil, &sgoIOErr{sgoNetErrKind(r), 0}
	}
	h, e := sgoNetHandle(sgoHPacketConn, fd, g.addr)
	if e != nil {
		return nil, e
	}
	h.v6 = g.v6
	return h, nil
}

// sgoNetDialUDP creates a connected non-blocking UDP socket bound to an ephemeral local port
// and pinned to peer g (D216).
func sgoNetDialUDP(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	if err := sgoTaskCancellation(sgoCurrent()); err != nil {
		return nil, &sgoIOErr{"Cancelled", 0}
	}
	fd := sgoSocketType(g, sgoSOCK_DGRAM)
	if fd < 0 {
		return nil, &sgoIOErr{sgoNetErrKind(fd), 0}
	}
	if g.v6 {
		if r := sgoSetsockoptInt(fd, sgoIPPROTO_IPV6, sgoIPV6_V6ONLY, 1); r < 0 {
			sgoCloseFD(fd)
			return nil, &sgoIOErr{sgoNetErrKind(r), 0}
		}
	}
	sa := new(sgoSockaddrBuf)
	n := sgoSockaddr(sa, g)
	r := sgoConnectSys(fd, sa, n)
	for r == -sgoEINTR {
		r = sgoConnectSys(fd, sa, n)
	}
	if r < 0 {
		sgoCloseFD(fd)
		return nil, &sgoIOErr{sgoNetErrKind(r), 0}
	}
	h, e := sgoNetHandle(sgoHPacketConn, fd, g.addr)
	if e != nil {
		return nil, e
	}
	h.v6 = g.v6
	h.connected = true
	h.peerAddr = g.addr
	return h, nil
}

// sgoNetUDPReadFrom reads one UDP datagram of at most limit bytes from h (cancellable on netpoll).
func sgoNetUDPReadFrom(h *sgoHandle, limit int) (string, string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "PacketConn.ReadFrom"); e != nil {
		return "", "", e
	}
	defer sgoHandleEnd(h)
	if limit < 0 {
		limit = 0
	}
	if limit > 65535 {
		limit = 65535
	}
	if h.pkt != nil {
		return sgoFakeUDPReadFrom(h, limit)
	}
	buf := make([]byte, max(limit, 1))
	for {
		n, fromG, fromPort := sgoRecvFrom(h.fd, unsafe.Pointer(&buf[0]), int32(limit))
		KeepAlive(buf)
		switch {
		case n >= 0:
			peer := h.peerAddr
			if fromPort != 0 {
				peer = sgoFormatAddr(&fromG, fromPort)
			}
			return string(buf[:n]), peer, nil
		case n == -sgoEINTR:
			continue
		case n == -sgoEAGAIN:
			if e := sgoNetAwait(h, 'r'); e != nil {
				return "", "", e
			}
			continue
		}
		return "", "", &sgoIOErr{sgoNetErrKind(n), 0}
	}
}

// sgoNetUDPWriteTo sends one UDP datagram data to addr over h (cancellable on netpoll).
func sgoNetUDPWriteTo(h *sgoHandle, data, addr string) (int, *sgoIOErr) {
	if e := sgoHandleBegin(h, "PacketConn.WriteTo"); e != nil {
		return 0, e
	}
	defer sgoHandleEnd(h)
	var dst sgoNetGrant
	if !sgoParseConcrete(addr, false, true, false, false, &dst) {
		panic(error(&sgoFailure{"InvalidArgument", "PacketConn.WriteTo: " + quoteKind(addr) + " is not a valid IP:PORT", ""}))
	}
	if h.connected {
		if dst.addr != h.peerAddr {
			panic(error(&sgoFailure{"MissingCapability", "PacketConn.WriteTo " + quoteKind(addr) + ": connected UDP socket permits only peer " + quoteKind(h.peerAddr), ""}))
		}
	} else {
		if _, ok := sgoNetGrantForUDP(addr, false); !ok {
			panic(error(&sgoFailure{"MissingCapability", "PacketConn.WriteTo " + quoteKind(addr) + ": no udp connect grant covers this endpoint", ""}))
		}
	}
	if dst.v6 != h.v6 {
		panic(error(&sgoFailure{"InvalidArgument", "PacketConn.WriteTo " + quoteKind(addr) + ": address family does not match socket", ""}))
	}
	if len(data) > sgoMaxUDPBytes {
		return 0, &sgoIOErr{"IOError", 0}
	}
	if h.pkt != nil {
		return sgoFakeUDPWriteTo(h, data, &dst)
	}
	var dummy byte
	p := unsafe.Pointer(&dummy)
	if len(data) > 0 {
		p = unsafe.Pointer(unsafe.StringData(data))
	}
	var sa *sgoSockaddrBuf
	var saLen uintptr
	if !h.connected {
		sa = new(sgoSockaddrBuf)
		saLen = sgoSockaddr(sa, &dst)
	}
	for {
		n := sgoSendTo(h.fd, p, int32(len(data)), sa, saLen)
		KeepAlive(data)
		switch {
		case n >= 0:
			return int(n), nil
		case n == -sgoEINTR:
			continue
		case n == -sgoEAGAIN:
			if e := sgoNetAwait(h, 'w'); e != nil {
				return 0, e
			}
			continue
		}
		return 0, &sgoIOErr{sgoNetErrKind(n), 0}
	}
}

// sgoNetUDPLocalAddr is pc.LocalAddr(): the bound canonical IP:PORT (D216).
func sgoNetUDPLocalAddr(h *sgoHandle) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "PacketConn.LocalAddr"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if h.pkt != nil {
		sgoLabPoint()
		return h.pkt.addr, nil
	}
	g, port, r := sgoLocalAddr(h.fd)
	if r < 0 {
		return "", &sgoIOErr{sgoNetErrKind(r), 0}
	}
	return sgoFormatAddr(&g, port), nil
}

// sgoNetUDPPeerAddr is pc.PeerAddr(): the connected peer's IP:PORT, or Unsupported if unconnected.
func sgoNetUDPPeerAddr(h *sgoHandle) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "PacketConn.PeerAddr"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if h.pkt != nil {
		sgoLabPoint()
		if !h.connected {
			return "", &sgoIOErr{kind: "Unsupported"}
		}
		return h.peerAddr, nil
	}
	if !h.connected {
		return "", &sgoIOErr{kind: "Unsupported"}
	}
	return h.peerAddr, nil
}

// sgoNetPeerAddr is c.PeerAddr(): the peer's canonical IP:PORT on a TCP connection (D204).
func sgoNetPeerAddr(h *sgoHandle) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Conn.PeerAddr"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		sgoLabPoint()
		if h.conn.unix {
			return "", &sgoIOErr{kind: "Unsupported"}
		}
		return h.conn.peer, nil
	}
	if h.unix {
		return "", &sgoIOErr{kind: "Unsupported"}
	}
	g, port, r := sgoPeerAddr(h.fd)
	if r < 0 {
		return "", &sgoIOErr{sgoNetErrKind(r), 0}
	}
	return sgoFormatAddr(&g, port), nil
}

// sgoNetPeerUID is c.PeerUID(): the peer's user ID on a Unix connection (D60).
func sgoNetPeerUID(h *sgoHandle) (int, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Conn.PeerUID"); e != nil {
		return 0, e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		sgoLabPoint()
		if h.conn.unix {
			return 1000, nil // lab: the peer is the run itself; a fixed, documented value
		}
		return 0, &sgoIOErr{kind: "Unsupported"}
	}
	if !h.unix {
		return 0, &sgoIOErr{kind: "Unsupported"}
	}
	uid, r := sgoPeerUID(h.fd)
	if r < 0 {
		return 0, &sgoIOErr{sgoNetErrKind(r), 0}
	}
	return uid, nil
}

// sgoNetPort is the local port of a socket handle.
func sgoNetPort(h *sgoHandle) int {
	p, r := sgoLocalPort(h.fd)
	if r < 0 {
		return 0
	}
	return int(p)
}

// sgoNetAccept waits for and accepts one connection on listener h; the connection is a handle of
// the calling task.
func sgoNetAccept(h *sgoHandle) (*sgoHandle, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Listener.Accept"); e != nil {
		return nil, e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		return sgoFakeAccept(h)
	}
	for {
		fd := sgoAccept(h.fd)
		switch {
		case fd >= 0:
			c, e := sgoNetHandle(sgoHConn, fd, h.name)
			if c != nil {
				c.unix = h.unix
			}
			return c, e
		case fd == -sgoEINTR:
			continue
		case fd == -sgoEAGAIN:
			if e := sgoNetAwait(h, 'r'); e != nil {
				return nil, e
			}
			continue
		}
		return nil, &sgoIOErr{sgoNetErrKind(fd), 0}
	}
}

// sgoConnRead reads at most max bytes from connection h: at least one, or EOF when the peer has
// closed its side, or Cancelled while waiting.
func sgoConnRead(h *sgoHandle, max int) (string, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Conn.Read"); e != nil {
		return "", e
	}
	defer sgoHandleEnd(h)
	if max <= 0 {
		return "", nil
	}
	if h.conn != nil {
		return sgoFakeConnRead(h, max)
	}
	buf := make([]byte, min(max, sgoIOChunk))
	for {
		n := read(h.fd, unsafe.Pointer(&buf[0]), int32(len(buf)))
		switch {
		case n > 0:
			return string(buf[:n]), nil
		case n == 0:
			return "", &sgoIOErr{"EOF", 0}
		case n == -sgoEINTR:
			continue
		case n == -sgoEAGAIN:
			if e := sgoNetAwait(h, 'r'); e != nil {
				return "", e
			}
			continue
		}
		return "", &sgoIOErr{sgoNetErrKind(n), 0}
	}
}

// sgoConnWrite writes all of s to connection h; cancellation while waiting for buffer space ends
// it with the progress so far (D55, D56).
func sgoConnWrite(h *sgoHandle, s string) (int, *sgoIOErr) {
	if e := sgoHandleBegin(h, "Conn.Write"); e != nil {
		return 0, e
	}
	defer sgoHandleEnd(h)
	if h.conn != nil {
		return sgoFakeConnWrite(h, s)
	}
	done := 0
	for done < len(s) {
		chunk := min(len(s)-done, sgoIOChunk)
		n := write1(uintptr(h.fd), add(unsafe.Pointer(unsafe.StringData(s)), uintptr(done)), int32(chunk))
		switch {
		case n > 0:
			done += int(n)
			continue
		case n == -sgoEINTR:
			continue
		case n == -sgoEAGAIN:
			if e := sgoNetAwait(h, 'w'); e != nil {
				e.progress = done
				return done, e
			}
			continue
		}
		return done, &sgoIOErr{sgoNetErrKind(n), done}
	}
	return done, nil
}
