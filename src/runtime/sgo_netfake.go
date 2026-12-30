// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// Lab fake of the network adapters (W09 step 4, D58; W35, D215, D216): a loopback network inside
// the run. A Dial to a granted endpoint connects to the run's open listener on that endpoint (else
// ConnectionRefused); there is no host network. Each direction of a TCP/Unix connection is an S-Go
// channel of string chunks and a listener's backlog is a channel of connections, so waiting,
// cancellation, choice points, and deadlock detection are those of channels. Closing one end
// closes both directions: the peer reads EOF after the data already sent, and its writes fail
// with ConnectionReset. UDP sockets (sgoFakePacketConn) deliver datagrams over buffered channels
// with deterministic ephemeral ports and wildcard-bind matching.

package runtime

import "unsafe"

// The lab network table (D146): what lies beyond the run's own listeners. The manifest's "net"
// lines, which sgo lab takes from the package's lab.net, are
//
//	resolve HOST IP [MS]     Resolve of HOST answers IP (in line order), after MS virtual ms
//	peer IP:PORT [MS]        a remote peer accepts after MS virtual ms; it sends "peer IP:PORT\n",
//	                         then end of stream, and takes up to 16 written chunks
//	blackhole IP:PORT        a connect is never answered: it waits 75 virtual seconds, then fails
//
// A dial to an endpoint that is neither a peer, a blackhole, nor a listener of the run is refused.
type sgoLabNetEntry struct {
	kind, host string
	at         sgoNetGrant // resolve: the address; peer, blackhole: the endpoint
	ms         int64
}

var sgoLabNet []sgoLabNetEntry

// sgoLabNetLine adds one manifest "net" line to the table; a malformed one is a defect (the driver
// validated lab.net).
func sgoLabNetLine(val string) {
	f := sgoFields(val, 4)
	var e sgoLabNetEntry
	ok := len(f) >= 2
	if ok {
		e.kind = f[0]
		switch {
		case f[0] == "resolve" && (len(f) == 3 || len(f) == 4):
			e.host = f[1]
			e.at, ok = sgoParseIPLit(f[2])
			ok = ok && sgoResolvable(&e.at) // a lab table cannot answer what production refuses (Y3)
			if len(f) == 4 {
				e.ms = sgoLabAtoi(f[3])
			}
		case (f[0] == "peer" && (len(f) == 2 || len(f) == 3)) || (f[0] == "blackhole" && len(f) == 2):
			ok = sgoParseAddr(f[1], &e.at)
			if len(f) == 3 {
				e.ms = sgoLabAtoi(f[2])
			}
		default:
			ok = false
		}
	}
	if !ok || e.ms < 0 {
		sgoDefect("lab manifest: malformed net line " + val)
	}
	sgoLabNet = append(sgoLabNet, e)
}

// sgoFakeResolve answers Dialer.Resolve in a lab run from the table: the addresses of host's
// resolve lines of the family, after the longest of their delays.
func sgoFakeResolve(host string, v6 bool) ([]sgoNetGrant, *sgoIOErr) {
	t := sgoCurrent()
	if sgoTaskCancellation(t) != nil {
		return nil, &sgoIOErr{"Cancelled", 0}
	}
	var out []sgoNetGrant
	wait := int64(0)
	for _, e := range sgoLabNet {
		if e.kind == "resolve" && e.host == host && e.at.v6 == v6 {
			out = append(out, e.at)
			wait = max(wait, e.ms)
		}
	}
	if sgoSleepFor(t, wait) != nil {
		return nil, &sgoIOErr{"Cancelled", 0}
	}
	return out, nil
}

// sgoFakeRemote dials a peer or blackhole of the table at g's endpoint; ok is false if there is none.
func sgoFakeRemote(g *sgoNetGrant) (h *sgoHandle, e *sgoIOErr, ok bool) {
	if g.unix {
		return nil, nil, false
	}
	t := sgoCurrent()
	for _, x := range sgoLabNet {
		if (x.kind != "peer" && x.kind != "blackhole") || x.at.ip != g.ip || x.at.v6 != g.v6 || x.at.port != g.port {
			continue
		}
		if x.kind == "blackhole" {
			if sgoSleepFor(t, 75000) != nil {
				return nil, &sgoIOErr{"Cancelled", 0}, true
			}
			return nil, &sgoIOErr{"IOError", 0}, true
		}
		if sgoSleepFor(t, x.ms) != nil {
			return nil, &sgoIOErr{"Cancelled", 0}, true
		}
		addr := sgoFormatAddr(&x.at, x.at.port)
		local := sgoFakeLoopbackAddr(x.at.v6, sgoFakeNextPort())
		in, out := sgoChanNew(sgoFakeChunks), sgoChanNew(sgoFakeChunks)
		p, err := sgoChanReserve(in, t) // an empty buffered channel: never waits
		if err != nil {
			return nil, &sgoIOErr{"Cancelled", 0}, true
		}
		greeting := new(string)
		*greeting = "peer " + addr + "\n"
		if sgoChanCommit(p, unsafe.Pointer(greeting)) != nil {
			return nil, &sgoIOErr{"ConnectionReset", 0}, true
		}
		sgoChanClose(in)
		h := sgoHandleNew(sgoHConn, -1, addr)
		h.conn = &sgoFakeConn{in: in, out: out, addr: addr, local: local, peer: addr}
		return h, nil, true
	}
	return nil, nil, false
}

const (
	sgoFakeChunks   = 16 // capacity of a TCP direction, in chunks
	sgoFakeBacklog  = 16 // pending connections of a listener
	sgoFakeUDPQueue = 64 // buffered datagrams per fake UDP socket
)

type sgoFakeConn struct {
	in, out *sgoChan // connections: received and sent chunks (*string)
	pend    string   // the rest of a chunk longer than a Read's max
	backlog *sgoChan // listeners: pending server ends (*sgoFakeConn)
	addr    string
	local   string // LocalAddr of a TCP connection (D215)
	peer    string // PeerAddr of a TCP connection (D204)
	unix    bool
	v6      bool
	any     bool   // listener bound to 0.0.0.0 or ::
	port    uint16
}

// sgoFakeListeners are the open fake listeners of the run (serialized by the baton).
var sgoFakeListeners []*sgoFakeConn

// sgoFakeEphemeral assigns deterministic client and ephemeral-bind ports in lab runs.
var sgoFakeEphemeral uint16 = 49152

func sgoFakeNextPort() uint16 {
	p := sgoFakeEphemeral
	sgoFakeEphemeral++
	if sgoFakeEphemeral < 49152 {
		sgoFakeEphemeral = 49152
	}
	return p
}

func sgoFakeLoopbackAddr(v6 bool, port uint16) string {
	var lg sgoNetGrant
	if v6 {
		lg.v6 = true
		lg.ip[15] = 1
	} else {
		lg.ip[10], lg.ip[11], lg.ip[12], lg.ip[15] = 0xff, 0xff, 127, 1
	}
	return sgoFormatAddr(&lg, port)
}

func sgoFakeIsAnyIP(g *sgoNetGrant) bool {
	if !g.v6 {
		return g.ip[12] == 0 && g.ip[13] == 0 && g.ip[14] == 0 && g.ip[15] == 0
	}
	for _, b := range g.ip {
		if b != 0 {
			return false
		}
	}
	return true
}

func sgoFakeListen(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	sgoLabPoint()
	addr := g.addr
	port := g.port
	if !g.unix && port == 0 {
		for tries := 0; tries < 16384; tries++ {
			cand := sgoFakeNextPort()
			candAddr := sgoFormatAddr(g, cand)
			clash := false
			for _, l := range sgoFakeListeners {
				if l.addr == candAddr {
					clash = true
					break
				}
			}
			if !clash {
				port, addr = cand, candAddr
				break
			}
		}
		if port == 0 {
			return nil, &sgoIOErr{kind: "AddressInUse"}
		}
	}
	for _, l := range sgoFakeListeners {
		if l.addr == addr {
			return nil, &sgoIOErr{kind: "AddressInUse"}
		}
	}
	l := &sgoFakeConn{
		backlog: sgoChanNew(sgoFakeBacklog),
		addr:    addr,
		unix:    g.unix,
		v6:      g.v6,
		any:     !g.unix && sgoFakeIsAnyIP(g),
		port:    port,
	}
	sgoFakeListeners = append(sgoFakeListeners, l)
	h := sgoHandleNew(sgoHListener, -1, addr)
	h.conn = l
	return h, nil
}

func sgoFakeDial(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	sgoLabPoint()
	t := sgoCurrent()
	if sgoTaskCancellation(t) != nil {
		return nil, &sgoIOErr{kind: "Cancelled"}
	}
	if h, e, ok := sgoFakeRemote(g); ok {
		return h, e
	}
	var l *sgoFakeConn
	for _, x := range sgoFakeListeners {
		if x.addr == g.addr {
			l = x
			break
		}
	}
	if l == nil && !g.unix {
		for _, x := range sgoFakeListeners {
			if !x.unix && x.any && x.v6 == g.v6 && x.port == g.port {
				l = x
				break
			}
		}
	}
	if l == nil {
		return nil, &sgoIOErr{kind: "ConnectionRefused"}
	}
	a, b := sgoChanNew(sgoFakeChunks), sgoChanNew(sgoFakeChunks)
	var clientPeer, serverPeer, serverLocal string
	if !g.unix {
		clientPeer = sgoFormatAddr(g, g.port)
		serverLocal = clientPeer
		serverPeer = sgoFakeLoopbackAddr(g.v6, sgoFakeNextPort())
	}
	client := &sgoFakeConn{in: a, out: b, addr: g.addr, local: serverPeer, peer: clientPeer, unix: g.unix}
	server := &sgoFakeConn{in: b, out: a, addr: g.addr, local: serverLocal, peer: serverPeer, unix: g.unix}
	p, err := sgoChanReserve(l.backlog, t) // a full backlog waits, as a real connect does
	if err != nil {
		if err == sgoErrReserveClosed {
			return nil, &sgoIOErr{kind: "ConnectionRefused"}
		}
		return nil, &sgoIOErr{kind: "Cancelled"}
	}
	if sgoChanCommit(p, unsafe.Pointer(server)) != nil {
		return nil, &sgoIOErr{kind: "ConnectionRefused"}
	}
	h := sgoHandleNew(sgoHConn, -1, g.addr)
	h.conn = client
	return h, nil
}

func sgoFakeAccept(h *sgoHandle) (*sgoHandle, *sgoIOErr) {
	sgoLabPoint()
	v, ok, err := sgoChanReceive(h.conn.backlog, sgoCurrent())
	switch {
	case err != nil:
		return nil, &sgoIOErr{kind: "Cancelled"}
	case !ok:
		return nil, &sgoIOErr{kind: "HandleClosed"}
	}
	c := sgoHandleNew(sgoHConn, -1, h.name)
	c.conn = (*sgoFakeConn)(v)
	return c, nil
}

func sgoFakeConnRead(h *sgoHandle, max int) (string, *sgoIOErr) {
	sgoLabPoint()
	c := h.conn
	if c.pend == "" {
		v, ok, err := sgoChanReceive(c.in, sgoCurrent())
		switch {
		case err != nil:
			return "", &sgoIOErr{kind: "Cancelled"}
		case !ok:
			return "", &sgoIOErr{kind: "EOF"}
		}
		c.pend = *(*string)(v)
	}
	n := min(max, len(c.pend))
	s := c.pend[:n]
	c.pend = c.pend[n:]
	return s, nil
}

func sgoFakeConnWrite(h *sgoHandle, s string) (int, *sgoIOErr) {
	c := h.conn
	t := sgoCurrent()
	done := 0
	for done < len(s) {
		sgoLabPoint()
		p, err := sgoChanReserve(c.out, t)
		if err != nil {
			if err == sgoErrReserveClosed {
				return done, &sgoIOErr{"ConnectionReset", done}
			}
			return done, &sgoIOErr{"Cancelled", done}
		}
		chunk := new(string)
		*chunk = s[done : done+min(len(s)-done, sgoIOChunk)]
		if sgoChanCommit(p, unsafe.Pointer(chunk)) != nil {
			return done, &sgoIOErr{"ConnectionReset", done}
		}
		done += len(*chunk)
	}
	return done, nil
}

// sgoFakeConnClose closes a fake connection (both directions) or listener (its pending
// connections are closed, so their dialers read EOF).
func sgoFakeConnClose(h *sgoHandle) {
	c := h.conn
	h.conn = nil
	if c.backlog == nil {
		sgoChanClose(c.in)
		sgoChanClose(c.out)
		return
	}
	for i, l := range sgoFakeListeners {
		if l == c {
			sgoFakeListeners = append(sgoFakeListeners[:i:i], sgoFakeListeners[i+1:]...)
			break
		}
	}
	sgoChanClose(c.backlog)
	// The pending connections are taken directly: closing must not depend on the closer's
	// cancellation state, and a closed channel accepts no new ones.
	// They are popped one at a time, so nothing is collected under the lock (W12 R9).
	for {
		lock(&c.backlog.lock)
		if c.backlog.count == 0 {
			sgoChanCheck(c.backlog)
			unlock(&c.backlog.lock)
			return
		}
		s := (*sgoFakeConn)(c.backlog.qpop())
		sgoChanCheck(c.backlog)
		unlock(&c.backlog.lock)
		sgoChanClose(s.in)
		sgoChanClose(s.out)
	}
}

// sgoFakeDatagram is one queued UDP datagram in a lab run (D216).
type sgoFakeDatagram struct {
	data string
	from string
}

// sgoFakePacketConn is a fake UDP socket in a lab run (D216).
type sgoFakePacketConn struct {
	in   *sgoChan // incoming *sgoFakeDatagram values
	addr string   // bound canonical IP:PORT
	ip   [16]byte
	v6   bool
	any  bool // bound to 0.0.0.0 or ::
	port uint16
	peer string // connected peer canonical IP:PORT (DialUDP), or ""
}

// sgoFakeUDPs are the open fake UDP sockets of the run (serialized by the lab baton).
var sgoFakeUDPs []*sgoFakePacketConn

func sgoFakeAllocUDPPort(g *sgoNetGrant) (uint16, string, bool) {
	for tries := 0; tries < 16384; tries++ {
		cand := sgoFakeNextPort()
		candAddr := sgoFormatAddr(g, cand)
		clash := false
		for _, u := range sgoFakeUDPs {
			if u.addr == candAddr {
				clash = true
				break
			}
		}
		if !clash {
			return cand, candAddr, true
		}
	}
	return 0, "", false
}

func sgoFakeListenUDP(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	sgoLabPoint()
	c := *g
	if c.port == 0 {
		p, a, ok := sgoFakeAllocUDPPort(&c)
		if !ok {
			return nil, &sgoIOErr{kind: "AddressInUse"}
		}
		c.port, c.addr = p, a
	}
	for _, u := range sgoFakeUDPs {
		if u.addr == c.addr {
			return nil, &sgoIOErr{kind: "AddressInUse"}
		}
	}
	p := &sgoFakePacketConn{
		in:   sgoChanNew(sgoFakeUDPQueue),
		addr: c.addr,
		ip:   c.ip,
		v6:   c.v6,
		any:  sgoFakeIsAnyIP(&c),
		port: c.port,
	}
	sgoFakeUDPs = append(sgoFakeUDPs, p)
	h := sgoHandleNew(sgoHPacketConn, -1, c.addr)
	h.v6 = c.v6
	h.pkt = p
	return h, nil
}

func sgoFakeDialUDP(g *sgoNetGrant) (*sgoHandle, *sgoIOErr) {
	sgoLabPoint()
	if sgoTaskCancellation(sgoCurrent()) != nil {
		return nil, &sgoIOErr{kind: "Cancelled"}
	}
	var lg sgoNetGrant
	if g.v6 {
		lg.v6 = true
		lg.ip[15] = 1
	} else {
		lg.ip[10], lg.ip[11], lg.ip[12], lg.ip[15] = 0xff, 0xff, 127, 1
	}
	port, localAddr, ok := sgoFakeAllocUDPPort(&lg)
	if !ok {
		return nil, &sgoIOErr{kind: "AddressInUse"}
	}
	p := &sgoFakePacketConn{
		in:   sgoChanNew(sgoFakeUDPQueue),
		addr: localAddr,
		ip:   lg.ip,
		v6:   lg.v6,
		port: port,
		peer: g.addr,
	}
	sgoFakeUDPs = append(sgoFakeUDPs, p)
	h := sgoHandleNew(sgoHPacketConn, -1, g.addr)
	h.v6 = g.v6
	h.connected = true
	h.peerAddr = g.addr
	h.pkt = p
	return h, nil
}

func sgoFakeUDPWriteTo(h *sgoHandle, data string, dst *sgoNetGrant) (int, *sgoIOErr) {
	sgoLabPoint()
	t := sgoCurrent()
	if sgoTaskCancellation(t) != nil {
		return 0, &sgoIOErr{kind: "Cancelled"}
	}
	var target *sgoFakePacketConn
	for _, u := range sgoFakeUDPs {
		if u.v6 == dst.v6 && u.port == dst.port && !u.any && u.ip == dst.ip {
			target = u
			break
		}
	}
	if target == nil {
		for _, u := range sgoFakeUDPs {
			if u.v6 == dst.v6 && u.port == dst.port && u.any {
				target = u
				break
			}
		}
	}
	if target != nil {
		srcAddr := h.pkt.addr
		if h.pkt.any {
			srcAddr = sgoFakeLoopbackAddr(h.pkt.v6, h.pkt.port)
		}
		if target.peer == "" || target.peer == srcAddr {
			dg := &sgoFakeDatagram{data: data, from: srcAddr}
			lock(&target.in.lock)
			canSend := !target.in.closed && (target.in.count < target.in.cap || target.in.recvs.first != nil)
			unlock(&target.in.lock)
			if canSend {
				if p, err := sgoChanReserve(target.in, t); err == nil {
					sgoChanCommit(p, unsafe.Pointer(dg))
				}
			}
		}
	}
	return len(data), nil
}

func sgoFakeUDPReadFrom(h *sgoHandle, limit int) (string, string, *sgoIOErr) {
	sgoLabPoint()
	v, ok, err := sgoChanReceive(h.pkt.in, sgoCurrent())
	switch {
	case err != nil:
		return "", "", &sgoIOErr{kind: "Cancelled"}
	case !ok:
		return "", "", &sgoIOErr{kind: "HandleClosed"}
	}
	dg := (*sgoFakeDatagram)(v)
	s := dg.data
	if len(s) > limit {
		s = s[:limit]
	}
	return s, dg.from, nil
}

func sgoFakeUDPClose(h *sgoHandle) {
	p := h.pkt
	h.pkt = nil
	for i, u := range sgoFakeUDPs {
		if u == p {
			sgoFakeUDPs = append(sgoFakeUDPs[:i:i], sgoFakeUDPs[i+1:]...)
			break
		}
	}
	sgoChanClose(p.in)
}
