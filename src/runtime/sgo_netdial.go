// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

package runtime

// Delegated dialing (W18, D143; W21, D148; W35, D215, D216): what Happy Eyeballs (RFC 8305),
// reverse proxies, ACME clients, and QUIC clients need beyond nurseries.
//
// A dialer is a resource created by the root task (in its body or one of its nurseries) from
// endpoints (exact or bounded patterns) subsumed by its connect grants. Every task inside the
// dialer's scope dials any permitted endpoint (TCP/Unix via Dial, UDP via DialUDP), and the
// connection is a resource of the scope the call names.

import "unsafe"

type sgoDialer struct {
	allow    []sgoNetGrant // attenuated connect endpoints (IP, CIDR, Unix, host, or wildcard; TCP or UDP)
	mu       mutex         // guards resolved: tasks inside the dialer's scope resolve concurrently
	resolved []sgoNetGrant // addresses Resolve returned for its host-name endpoints (D145, D215)
}

//go:linkname sgo_dialerNew sgo.runtime_dialerNew
func sgo_dialerNew(task, nurs unsafe.Pointer, endpoints []string) unsafe.Pointer {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Dialer")
	d := &sgoDialer{}
	for _, a := range endpoints {
		var sub sgoNetGrant
		sub.addr = a
		if !sgoParseEndpoint(a, &sub) {
			panic(error(&sgoFailure{"MissingCapability", "Dialer " + quoteKind(a) + ": not a valid connect endpoint", ""}))
		}
		var matched *sgoNetGrant
		for i := range sgoNetGrants {
			if !sgoNetGrants[i].listen && sgoNetGrantSubsumes(&sgoNetGrants[i], &sub) {
				matched = &sgoNetGrants[i]
				break
			}
		}
		if matched == nil {
			panic(error(&sgoFailure{"MissingCapability", "Dialer " + quoteKind(a) + ": no connect grant covers this endpoint", ""}))
		}
		if sub.unix {
			if sub.unixWild {
				sub.path, sub.app, sub.name, sub.err, sub.addr = matched.path, matched.app, matched.name, matched.err, matched.addr
			} else if resolved, ok := sgoResolveUnixMatch(matched, &sub); ok {
				sub = resolved
			}
		} else if !sub.hostWild && sub.host == "" && !sub.portWild {
			sub.addr = sgoFormatAddr(&sub, sub.port)
		}
		d.allow = append(d.allow, sub)
	}
	h := sgoHandleNew(sgoHDialer, -1, "dialer")
	h.dial = d
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h)
}

// sgoDialerMatch checks whether d permits dialing concrete addr (TCP/Unix if !udp, UDP if udp),
// either directly via d.allow or via an address previously returned by d.Resolve.
func sgoDialerMatch(d *sgoDialer, addr string, udp bool) (sgoNetGrant, bool) {
	var c sgoNetGrant
	if !sgoParseConcrete(addr, false, udp, !udp, false, &c) {
		return sgoNetGrant{}, false
	}
	for i := range d.allow {
		x := &d.allow[i]
		if c.unix {
			if resolved, ok := sgoResolveUnixMatch(x, &c); ok {
				return resolved, true
			}
			continue
		}
		if sgoNetGrantMatchesConcrete(x, &c) {
			return c, true
		}
	}
	if !c.unix {
		lock(&d.mu)
		for i := range d.resolved {
			r := &d.resolved[i]
			if r.udp == udp && r.ip == c.ip && r.v6 == c.v6 && (r.portWild || r.port == c.port) {
				unlock(&d.mu)
				return c, true
			}
		}
		unlock(&d.mu)
	}
	return sgoNetGrant{}, false
}

//go:linkname sgo_dialerDial sgo.runtime_dialerDial
func sgo_dialerDial(p, task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	h := (*sgoHandle)(p)
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Dialer.Dial")
	if e := sgoHandleBegin(h, "Dialer.Dial"); e != nil {
		return nil, sgoIOResult(e, "Dialer.Dial")
	}
	defer sgoHandleEnd(h)
	g, ok := sgoDialerMatch(h.dial, addr, false)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "Dialer.Dial " + quoteKind(addr) + ": not an endpoint of this dialer nor an address it resolved", ""}))
	}
	return sgoDialGrantInto(&g, "Dialer.Dial", l, n, b)
}

//go:linkname sgo_dialerDialUDP sgo.runtime_dialerDialUDP
func sgo_dialerDialUDP(p, task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	h := (*sgoHandle)(p)
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Dialer.DialUDP")
	if e := sgoHandleBegin(h, "Dialer.DialUDP"); e != nil {
		return nil, sgoIOResult(e, "Dialer.DialUDP")
	}
	defer sgoHandleEnd(h)
	g, ok := sgoDialerMatch(h.dial, addr, true)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "Dialer.DialUDP " + quoteKind(addr) + ": not a udp endpoint of this dialer nor a udp address it resolved", ""}))
	}
	return sgoDialUDPGrantInto(&g, "Dialer.DialUDP", l, n, b)
}

// sgo_dialerResolve resolves host, a host name some endpoint of the dialer matches (exact,
// "*.DOMAIN", or "*"), for family "ip4" (A records) or "ip6" (AAAA): it returns IP:PORT for each
// resolved address and each matching fixed port (or bare canonical IP when matched only by
// wildcard-port entries), in answer order; none is not an error. The dialer may dial the returned
// addresses from then on under their matching protocol (TCP or UDP) and ports (D145, D215, D216).
//
//go:linkname sgo_dialerResolve sgo.runtime_dialerResolve
func sgo_dialerResolve(p unsafe.Pointer, host, family string) ([]string, error) {
	h := (*sgoHandle)(p)
	if family != "ip4" && family != "ip6" {
		panic(error(&sgoFailure{"InvalidArgument", "Dialer.Resolve: family " + quoteKind(family) + " is neither \"ip4\" nor \"ip6\"", ""}))
	}
	if e := sgoHandleBegin(h, "Dialer.Resolve"); e != nil {
		return nil, sgoIOResult(e, "Dialer.Resolve")
	}
	defer sgoHandleEnd(h)
	if !sgoHostName(host) {
		panic(error(&sgoFailure{"MissingCapability", "Dialer.Resolve " + quoteKind(host) + ": not a canonical host name", ""}))
	}
	d := h.dial
	var matched []*sgoNetGrant
	hasFixed := false
	for i := range d.allow {
		x := &d.allow[i]
		if sgoHostMatches(x, host) {
			matched = append(matched, x)
			if !x.portWild {
				hasFixed = true
			}
		}
	}
	if len(matched) == 0 {
		panic(error(&sgoFailure{"MissingCapability", "Dialer.Resolve " + quoteKind(host) + ": no endpoint of this dialer matches this host", ""}))
	}
	ips, e := sgoResolveHost(host, family == "ip6")
	if e != nil {
		return nil, sgoIOResult(e, "Dialer.Resolve")
	}
	// Build the new entries outside the lock (no allocation under a runtime
	// lock, W12 R9); the lock only publishes the grown table.
	var out []string
	var add []sgoNetGrant
	hasOut := func(s string) bool {
		for _, x := range out {
			if x == s {
				return true
			}
		}
		return false
	}
	for i := range ips {
		for _, pg := range matched {
			r := ips[i]
			r.udp = pg.udp
			r.port = pg.port
			r.portWild = pg.portWild
			r.host, r.hostWild = "", false
			if !r.portWild {
				r.addr = sgoFormatAddr(&r, r.port)
				if !hasOut(r.addr) {
					out = append(out, r.addr)
				}
			} else if !hasFixed {
				ipStr := sgoFormatIP(&r)
				if !hasOut(ipStr) {
					out = append(out, ipStr)
				}
			}
			if !sgoGrantIn(add, &r) {
				add = append(add, r)
			}
		}
	}
	sgoDialerPublish(d, add)
	return out, nil
}

// sgoDialerPublish adds the entries of add that d.resolved lacks. The grown table is built outside
// the lock (no allocation under a runtime lock, W12 R9); the lock only checks and publishes it.
func sgoDialerPublish(d *sgoDialer, add []sgoNetGrant) {
	for {
		lock(&d.mu)
		cur := d.resolved
		unlock(&d.mu)
		// Re-resolving keeps one entry per address, protocol, and port (W18 review Y2).
		grown := make([]sgoNetGrant, len(cur), len(cur)+len(add))
		copy(grown, cur)
		for i := range add {
			if !sgoGrantIn(cur, &add[i]) {
				grown = append(grown, add[i])
			}
		}
		lock(&d.mu)
		if len(d.resolved) == len(cur) {
			d.resolved = grown
			unlock(&d.mu)
			return
		}
		unlock(&d.mu)
	}
}

// sgoGrantIn reports whether list holds an entry with g's address, family, protocol, and port.
func sgoGrantIn(list []sgoNetGrant, g *sgoNetGrant) bool {
	for i := range list {
		if list[i].ip == g.ip && list[i].v6 == g.v6 && list[i].udp == g.udp && list[i].port == g.port && list[i].portWild == g.portWild {
			return true
		}
	}
	return false
}
