// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// File and network grants (W09, D52, D57; W35, D215, D216).
//
// The main sgo.mod declares them; the driver passes their canonical text to the linker
// (-sgoiogrants), which records it in sgoIOGrants: one grant per line,
//
//	dir NAME ro|rw PATH
//	connect [udp:]ENDPOINT | unix:PATH
//	listen  [udp:]ENDPOINT | unix:PATH
//	env NAME|PREFIX*
//	args ro|rw
//
// where ENDPOINT is IP:PORT, IP:*, CIDR:PORT, CIDR:*, or (connect only) HOST:PORT, HOST:*,
// *.DOMAIN:PORT, *.DOMAIN:*, *:PORT, *:*. When the program starts, each granted directory is
// opened once, relative to the working directory at start unless PATH is absolute, and held:
// later renames of PATH do not move the grant. A directory that cannot be opened is not an error
// at start; every operation on it reports the failure.

package runtime

var sgoIOGrants string

type sgoDirGrant struct {
	name string
	ro   bool
	path string
	fd   int32
	err  string       // the error kind of the open at start, or ""
	fake *sgoFakeNode // lab runs: the in-memory tree (sgo_iofake.go)
	mk   []*byte      // an application directory to create on first use (sgo_appdir.go, D182)
	lazy *byte        // an argument path, opened on first use (sgo_argpath.go, D181)
}

type sgoNetGrant struct {
	listen    bool
	udp       bool // UDP datagram grant or endpoint (D216)
	addr      string
	unix      bool // a Unix domain socket at path (D60)
	unixWild  bool // true for directory-confined Unix wildcard "unix:DIR/*" (path holds DIR without "/*", D220)
	path      string
	ip        [16]byte
	v6        bool
	prefixLen uint8  // 0..32 (IPv4) or 0..128 (IPv6); exact IP has 32 / 128
	port      uint16 // 1..65535 (or 0 when portWild, or ephemeral concrete listen port)
	portWild  bool   // true when pattern used ':*' (D215)
	host      string // canonical host name, or suffix for "*.suffix", or "" for "*"
	hostWild  bool   // true for "*" (host=="") or "*.suffix" (host==suffix) (D215)
	app       bool   // a socket in the application's runtime directory (D182)
	name      string // its address as the program writes it: @runtime/NAME or @runtime/*, without the application
	err       string // why the endpoint is unusable: an application socket that cannot be placed
}

var (
	sgoDirGrants []sgoDirGrant
	sgoNetGrants []sgoNetGrant
)

// sgoIOGrantsInit parses sgoIOGrants and opens the granted directories. The linker accepts only
// well-formed text, so anything else is a defect of the build.
func sgoIOGrantsInit() {
	for s := sgoIOGrants; s != ""; {
		line := s
		s = ""
		for i := 0; i < len(line); i++ {
			if line[i] == '\n' {
				line, s = line[:i], line[i+1:]
				break
			}
		}
		f := sgoFields(line, 4)
		switch {
		case len(f) == 4 && f[0] == "dir" && (f[2] == "ro" || f[2] == "rw"):
			g := sgoDirGrant{name: f[1], ro: f[2] == "ro", path: f[3], fd: -1}
			if sgoLab != nil {
				g.fake = &sgoFakeNode{dir: true, modTimeNs: sgoLabNowNs()}
			} else if p, ok := sgoAppPath(g.path); !ok {
				g.err = "NotFound" // an application directory with no HOME or runtime directory (D182)
			} else {
				app := p != g.path
				g.path = p
				fd := sgoOpenat(sgoAT_FDCWD, sgoCString(g.path), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)
				if fd < 0 {
					g.err = sgoErrKind(fd)
					if app && g.err == "NotFound" && !g.ro {
						sgoAppDirPrepare(&g) // created on first use (D182)
					}
				} else {
					g.fd = fd
				}
			}
			sgoDirGrants = append(sgoDirGrants, g)
		case len(f) == 2 && (f[0] == "connect" || f[0] == "listen"):
			g := sgoNetGrant{listen: f[0] == "listen", addr: f[1]}
			if !sgoParseEndpoint(f[1], &g) {
				throw("sgo: corrupt network grant")
			}
			if g.listen && (g.host != "" || g.hostWild) {
				throw("sgo: corrupt listen grant")
			}
			if g.unix && g.path[0] == '@' { // the application's runtime directory (D182, D220)
				if g.unixWild {
					// "@runtime/APP/*" parsed into g.path = "@runtime/APP", g.unixWild = true.
					g.name = "@runtime/*"
				} else {
					// "@runtime/APP/NAME" (the linker checked the form): the program writes @runtime/NAME.
					i := sgoIndexByte(g.path[len("@runtime/"):], '/') + len("@runtime/")
					g.name = "@runtime" + g.path[i:]
				}
			}
			if g.unix && g.path[0] == '@' && sgoLab == nil {
				p, ok := sgoAppPath(g.path)
				switch {
				case !ok:
					g.err = "NotFound"
				case (!g.unixWild && len(p) > sgoMaxUnixPath) || (g.unixWild && len(p)+2 > sgoMaxUnixPath):
					g.err = "PathRejected"
				default:
					g.path, g.app = p, true
				}
			}
			sgoNetGrants = append(sgoNetGrants, g)
		case len(f) == 2 && f[0] == "args" && (f[1] == "ro" || f[1] == "rw"): // argument paths (D181)
			sgoArgPathsInit(f[1] == "ro")
		case len(f) == 2 && f[0] == "env": // an environment variable or prefix (D180)
			sgoEnvGrants = append(sgoEnvGrants, f[1])
		default:
			throw("sgo: corrupt I/O grant set")
		}
	}
}

// sgoFields splits s at single spaces into at most n fields (the last keeps the rest).
func sgoFields(s string, n int) []string {
	var f []string
	for len(f) < n-1 {
		i := 0
		for i < len(s) && s[i] != ' ' {
			i++
		}
		if i == len(s) {
			break
		}
		f, s = append(f, s[:i]), s[i+1:]
	}
	return append(f, s)
}

// sgoParsePort parses a port string: either "*" (if allowWild), "0" (if allowZero), or 1..65535
// without leading zeros.
func sgoParsePort(s string, allowZero, allowWild bool) (port uint16, wild bool, ok bool) {
	if s == "*" {
		return 0, true, allowWild
	}
	if s == "" || len(s) > 5 {
		return 0, false, false
	}
	if s == "0" {
		return 0, false, allowZero
	}
	if s[0] == '0' {
		return 0, false, false
	}
	n := 0
	for _, c := range []byte(s) {
		if c < '0' || c > '9' || n > 65535 {
			return 0, false, false
		}
		n = n*10 + int(c-'0')
	}
	if n < 1 || n > 65535 {
		return 0, false, false
	}
	return uint16(n), false, true
}

// sgoParseIP4 parses a dotted-quad IPv4 literal into ip[12:16] with the v4-in-v6 prefix.
func sgoParseIP4(host string, ip *[16]byte) bool {
	*ip = [16]byte{}
	ip[10], ip[11] = 0xff, 0xff
	n, v, digits := 12, 0, 0
	for k := 0; k <= len(host); k++ {
		if k == len(host) || host[k] == '.' {
			if digits == 0 || v > 255 || n > 15 {
				return false
			}
			ip[n], n, v, digits = byte(v), n+1, 0, 0
			continue
		}
		c := host[k]
		if c < '0' || c > '9' {
			return false
		}
		v, digits = v*10+int(c-'0'), digits+1
	}
	return n == 16
}

// sgoParsePrefixBits parses "/BITS" where 0 <= BITS <= maxBits (no leading zeros except "0").
func sgoParsePrefixBits(s string, maxBits uint8) (uint8, bool) {
	if s == "" || len(s) > 3 {
		return 0, false
	}
	if len(s) > 1 && s[0] == '0' {
		return 0, false
	}
	n := 0
	for _, c := range []byte(s) {
		if c < '0' || c > '9' {
			return 0, false
		}
		n = n*10 + int(c-'0')
	}
	if n < 0 || n > int(maxBits) {
		return 0, false
	}
	return uint8(n), true
}

// sgoHasZeroHostBits reports whether all bits beyond prefixLen in ip are zero.
func sgoHasZeroHostBits(ip *[16]byte, v6 bool, prefixLen uint8) bool {
	off := 12
	total := 32
	if v6 {
		off = 0
		total = 128
	}
	if int(prefixLen) >= total {
		return true
	}
	full := int(prefixLen / 8)
	rem := prefixLen % 8
	if rem > 0 {
		mask := byte(0xff >> rem)
		if ip[off+full]&mask != 0 {
			return false
		}
		full++
	}
	for i := full; off+i < 16; i++ {
		if ip[off+i] != 0 {
			return false
		}
	}
	return true
}

// sgoParseAddr parses a concrete canonical IP:PORT: a.b.c.d:port or [h:h:...]:port (port 1..65535).
func sgoParseAddr(a string, g *sgoNetGrant) bool {
	return sgoParseAddrOpts(a, g, false, false, false)
}

// sgoParseAddrMaybeZero parses a concrete IP:PORT allowing port 0 (for ephemeral Listen/ListenUDP).
func sgoParseAddrMaybeZero(a string, g *sgoNetGrant) bool {
	return sgoParseAddrOpts(a, g, true, false, false)
}

// sgoParseAddrOpts parses IP:PORT, optionally allowing port 0, port '*', or CIDR prefix.
func sgoParseAddrOpts(a string, g *sgoNetGrant, allowZero, allowWild, allowCIDR bool) bool {
	i := len(a) - 1
	for i >= 0 && a[i] != ':' {
		i--
	}
	if i <= 0 || i == len(a)-1 {
		return false
	}
	port, wild, ok := sgoParsePort(a[i+1:], allowZero, allowWild)
	if !ok {
		return false
	}
	g.port, g.portWild = port, wild
	host := a[:i]
	if host[0] == '[' {
		if host[len(host)-1] != ']' {
			return false
		}
		inner := host[1 : len(host)-1]
		g.v6 = true
		g.prefixLen = 128
		if slash := sgoIndexByte(inner, '/'); slash >= 0 {
			if !allowCIDR {
				return false
			}
			bits, bok := sgoParsePrefixBits(inner[slash+1:], 128)
			if !bok || !sgoParseIP6(inner[:slash], &g.ip) || !sgoHasZeroHostBits(&g.ip, true, bits) {
				return false
			}
			g.prefixLen = bits
			return true
		}
		return sgoParseIP6(inner, &g.ip)
	}
	g.v6 = false
	g.prefixLen = 32
	if slash := sgoIndexByte(host, '/'); slash >= 0 {
		if !allowCIDR {
			return false
		}
		bits, bok := sgoParsePrefixBits(host[slash+1:], 32)
		if !bok || !sgoParseIP4(host[:slash], &g.ip) || !sgoHasZeroHostBits(&g.ip, false, bits) {
			return false
		}
		g.prefixLen = bits
		return true
	}
	return sgoParseIP4(host, &g.ip)
}

// sgoParseIP6 parses an IPv6 literal with at most one "::".
func sgoParseIP6(s string, ip *[16]byte) bool {
	var groups [8]uint16
	n, gap := 0, -1
	for k := 0; k < len(s); {
		if s[k] == ':' {
			if k+1 < len(s) && s[k+1] == ':' {
				if gap >= 0 {
					return false // a second "::"
				}
				gap, k = n, k+2
				continue
			}
			if k == 0 || k == len(s)-1 {
				return false // a single ":" at either end
			}
			k++
			continue
		}
		v, d := 0, 0
		for k < len(s) && s[k] != ':' {
			c := s[k]
			switch {
			case c >= '0' && c <= '9':
				v = v<<4 | int(c-'0')
			case c >= 'a' && c <= 'f':
				v = v<<4 | int(c-'a'+10)
			default:
				return false
			}
			d, k = d+1, k+1
		}
		if d == 0 || d > 4 || n == 8 {
			return false
		}
		groups[n], n = uint16(v), n+1
	}
	if gap >= 0 {
		if n == 8 {
			return false
		}
		copy(groups[8-(n-gap):], groups[gap:n])
		for k := gap; k < 8-(n-gap); k++ {
			groups[k] = 0
		}
	} else if n != 8 {
		return false
	}
	for k, v := range groups {
		ip[2*k], ip[2*k+1] = byte(v>>8), byte(v)
	}
	return true
}

// sgoMaxUnixPath is the portable limit of a Unix socket path (sun_path is 104 bytes on darwin,
// with the terminating NUL).
const sgoMaxUnixPath = 103

// sgoParseEndpoint parses a grant or Dialer endpoint pattern (optional "udp:" prefix, unix:PATH,
// IP:PORT, IP:*, CIDR:PORT, CIDR:*, HOST:PORT, HOST:*, *.DOMAIN:PORT, *.DOMAIN:*, *:PORT, *:*).
func sgoParseEndpoint(a string, g *sgoNetGrant) bool {
	listen, addr := g.listen, g.addr
	*g = sgoNetGrant{listen: listen, addr: addr}
	if len(a) >= 4 && a[:4] == "udp:" {
		g.udp = true
		a = a[4:]
	}
	if len(a) >= 5 && a[:5] == "unix:" {
		if g.udp {
			return false
		}
		p := a[5:]
		if p == "" || len(p) > sgoMaxUnixPath || sgoIndexByte(p, 0) >= 0 {
			return false
		}
		if sgoIndexByte(p, '*') >= 0 {
			if len(p) < 3 || p[len(p)-2] != '/' || p[len(p)-1] != '*' {
				return false
			}
			dir := p[:len(p)-2]
			if dir == "" || dir[len(dir)-1] == '/' || sgoIndexByte(dir, '*') >= 0 {
				return false
			}
			g.unix, g.unixWild, g.path = true, true, dir
			return true
		}
		g.unix, g.path = true, p
		return true
	}
	udp := g.udp
	if sgoParseAddrOpts(a, g, false, true, true) {
		return true
	}
	*g = sgoNetGrant{listen: listen, udp: udp, addr: addr}
	return sgoParseHostPort(a, g)
}

// sgoParseHostPort parses NAME:PORT, NAME:*, *.DOMAIN:PORT, *.DOMAIN:*, *:PORT, or *:* (D145, D215).
func sgoParseHostPort(a string, g *sgoNetGrant) bool {
	i := len(a) - 1
	for i >= 0 && a[i] != ':' {
		i--
	}
	if i <= 0 || i == len(a)-1 || i > 253 {
		return false
	}
	port, wild, ok := sgoParsePort(a[i+1:], false, true)
	if !ok {
		return false
	}
	h := a[:i]
	if h == "*" {
		g.host, g.hostWild, g.port, g.portWild = "", true, port, wild
		return true
	}
	if len(h) > 2 && h[0] == '*' && h[1] == '.' {
		suffix := h[2:]
		if len(suffix) > 251 || !sgoHostName(suffix) {
			return false
		}
		g.host, g.hostWild, g.port, g.portWild = suffix, true, port, wild
		return true
	}
	if !sgoHostName(h) {
		return false
	}
	g.host, g.hostWild, g.port, g.portWild = h, false, port, wild
	return true
}

// sgoHostName reports whether s is a canonical host name (see sgoParseHostPort).
func sgoHostName(s string) bool {
	if s == "" || len(s) > 253 {
		return false
	}
	letter, start := false, 0
	for k := 0; k <= len(s); k++ {
		if k == len(s) || s[k] == '.' {
			n := k - start
			if n < 1 || n > 63 || s[start] == '-' || s[k-1] == '-' {
				return false
			}
			start = k + 1
			continue
		}
		c := s[k]
		switch {
		case c >= 'a' && c <= 'z', c == '-':
			letter = true
		case c >= '0' && c <= '9':
		default:
			return false
		}
	}
	return letter
}

// sgoIPPrefixMatch reports whether the first bits of prefix match ip.
func sgoIPPrefixMatch(prefix, ip *[16]byte, v6 bool, bits uint8) bool {
	off := 12
	if v6 {
		off = 0
	}
	full := int(bits / 8)
	for i := 0; i < full; i++ {
		if prefix[off+i] != ip[off+i] {
			return false
		}
	}
	if rem := bits % 8; rem > 0 {
		mask := byte(0xff << (8 - rem))
		if prefix[off+full]&mask != ip[off+full]&mask {
			return false
		}
	}
	return true
}

// sgoHostMatches reports whether host grant pattern g matches concrete canonical host name h.
func sgoHostMatches(g *sgoNetGrant, h string) bool {
	if g.hostWild {
		if g.host == "" {
			return true // "*" matches any canonical host name
		}
		// "*.suffix" matches strict proper subdomains ("a.suffix", "a.b.suffix"), never "suffix".
		return len(h) > len(g.host)+1 && h[len(h)-len(g.host)-1] == '.' && h[len(h)-len(g.host):] == g.host
	}
	return g.host != "" && g.host == h
}

// sgoValidUnixWildName checks a single file name matched against a directory-confined Unix
// wildcard ("unix:DIR/*" or "unix:@runtime/*", D220): non-empty, single component (no '/'),
// not '.' or '..', no '*' or NUL; for @runtime/*, matches appName ([a-z0-9][a-z0-9._-]{0,63}).
func sgoValidUnixWildName(name string, app bool) bool {
	if name == "" || name == "." || name == ".." {
		return false
	}
	if app {
		if len(name) > 64 {
			return false
		}
		c0 := name[0]
		if !((c0 >= 'a' && c0 <= 'z') || (c0 >= '0' && c0 <= '9')) {
			return false
		}
		for i := 1; i < len(name); i++ {
			c := name[i]
			if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-') {
				return false
			}
		}
		return true
	}
	for i := 0; i < len(name); i++ {
		c := name[i]
		if c == '/' || c == '*' || c == 0 {
			return false
		}
	}
	return true
}

// sgoResolveUnixMatch matches concrete Unix endpoint c against Unix grant ng (exact or
// directory-confined wildcard) and returns the resolved concrete sgoNetGrant by value.
func sgoResolveUnixMatch(ng, c *sgoNetGrant) (sgoNetGrant, bool) {
	if !ng.unix || !c.unix || ng.listen != c.listen || ng.udp || c.udp {
		return sgoNetGrant{}, false
	}
	if sgoIndexByte(c.path, '*') >= 0 {
		return sgoNetGrant{}, false
	}
	if !ng.unixWild {
		if ng.path == c.path || (ng.name != "" && ng.name == c.path) {
			return *ng, true
		}
		return sgoNetGrant{}, false
	}
	if ng.name == "@runtime/*" {
		const pref = "@runtime/"
		if len(c.path) <= len(pref) || c.path[:len(pref)] != pref {
			return sgoNetGrant{}, false
		}
		elem := c.path[len(pref):]
		if !sgoValidUnixWildName(elem, true) {
			return sgoNetGrant{}, false
		}
		if ng.err != "" {
			return sgoNetGrant{listen: c.listen, unix: true, app: true, err: ng.err, addr: c.addr}, true
		}
		rp := ng.path + "/" + elem
		if sgoLab == nil && len(rp) > sgoMaxUnixPath {
			return sgoNetGrant{listen: c.listen, unix: true, app: ng.app, err: "PathRejected", addr: c.addr}, true
		}
		return sgoNetGrant{listen: c.listen, unix: true, app: ng.app, path: rp, addr: "unix:" + rp}, true
	}
	if len(c.path) <= len(ng.path)+1 || c.path[:len(ng.path)] != ng.path || c.path[len(ng.path)] != '/' {
		return sgoNetGrant{}, false
	}
	elem := c.path[len(ng.path)+1:]
	if !sgoValidUnixWildName(elem, false) {
		return sgoNetGrant{}, false
	}
	return sgoNetGrant{listen: c.listen, unix: true, path: c.path, addr: "unix:" + c.path}, true
}

// sgoNetGrantSubsumes reports whether grant ng subsumes sub (same direction and protocol,
// equal or narrower host/IP/CIDR/Unix and port set). Used for Dialer attenuation (D215, D220).
func sgoNetGrantSubsumes(ng, sub *sgoNetGrant) bool {
	if ng.listen != sub.listen || ng.udp != sub.udp {
		return false
	}
	if sub.unix {
		if !ng.unix {
			return false
		}
		if sub.unixWild {
			return ng.unixWild && (ng.path == sub.path || (ng.name != "" && ng.name == sub.path+"/*"))
		}
		_, ok := sgoResolveUnixMatch(ng, sub)
		return ok
	}
	if ng.unix {
		return false
	}
	if !ng.portWild && (sub.portWild || ng.port != sub.port) {
		return false
	}
	subIsHost := sub.host != "" || sub.hostWild
	ngIsHost := ng.host != "" || ng.hostWild
	if subIsHost != ngIsHost {
		return false
	}
	if subIsHost {
		if ng.hostWild {
			if ng.host == "" {
				return true // "*" subsumes any host or wildcard host
			}
			if sub.hostWild {
				if sub.host == "" {
					return false
				}
				return sub.host == ng.host || sgoHostMatches(ng, sub.host)
			}
			return sgoHostMatches(ng, sub.host)
		}
		return !sub.hostWild && ng.host == sub.host
	}
	return ng.v6 == sub.v6 && ng.prefixLen <= sub.prefixLen && sgoIPPrefixMatch(&ng.ip, &sub.ip, ng.v6, ng.prefixLen)
}

// sgoNetGrantMatchesConcrete reports whether grant ng permits concrete endpoint c (unix or IP:PORT).
func sgoNetGrantMatchesConcrete(ng, c *sgoNetGrant) bool {
	if ng.listen != c.listen || ng.udp != c.udp {
		return false
	}
	if c.unix {
		_, ok := sgoResolveUnixMatch(ng, c)
		return ok
	}
	if ng.unix || ng.host != "" || ng.hostWild {
		return false
	}
	if ng.v6 != c.v6 || !sgoIPPrefixMatch(&ng.ip, &c.ip, ng.v6, ng.prefixLen) {
		return false
	}
	if ng.portWild {
		return c.listen || c.port != 0
	}
	return c.port != 0 && ng.port == c.port
}

// sgoParseConcrete parses a concrete runtime target address (unix:PATH when allowUnix, else
// IP:PORT allowing port 0 when allowZero).
func sgoParseConcrete(addr string, listen, udp, allowUnix, allowZero bool, out *sgoNetGrant) bool {
	*out = sgoNetGrant{listen: listen, udp: udp, addr: addr}
	if allowUnix && len(addr) >= 5 && addr[:5] == "unix:" {
		p := addr[5:]
		if p == "" || len(p) > sgoMaxUnixPath || sgoIndexByte(p, 0) >= 0 {
			return false
		}
		out.unix, out.path = true, p
		return true
	}
	if !sgoParseAddrOpts(addr, out, allowZero, false, false) {
		return false
	}
	out.addr = sgoFormatAddr(out, out.port)
	return true
}

// sgoNetGrantFor returns a concrete grant permitting addr for TCP/Unix listening or connecting,
// and true, or zero and false. Host-name connect grants are returned only so Dial can report its
// specific error.
func sgoNetGrantFor(addr string, listen bool) (sgoNetGrant, bool) {
	var c sgoNetGrant
	if sgoParseConcrete(addr, listen, false, true, listen, &c) {
		for i := range sgoNetGrants {
			ng := &sgoNetGrants[i]
			if c.unix {
				if resolved, ok := sgoResolveUnixMatch(ng, &c); ok {
					return resolved, true
				}
				continue
			}
			if sgoNetGrantMatchesConcrete(ng, &c) {
				return c, true
			}
		}
		return sgoNetGrant{}, false
	}
	if !listen {
		var h sgoNetGrant
		if sgoParseHostPort(addr, &h) && !h.hostWild && !h.portWild {
			for i := range sgoNetGrants {
				ng := &sgoNetGrants[i]
				if sgoNetGrantSubsumes(ng, &h) {
					return h, true
				}
			}
		}
	}
	return sgoNetGrant{}, false
}

// sgoNetGrantForUDP returns a concrete grant permitting addr for UDP listening or sending, and
// true, or zero and false.
func sgoNetGrantForUDP(addr string, listen bool) (sgoNetGrant, bool) {
	var c sgoNetGrant
	if !sgoParseConcrete(addr, listen, true, false, listen, &c) {
		return sgoNetGrant{}, false
	}
	for i := range sgoNetGrants {
		ng := &sgoNetGrants[i]
		if sgoNetGrantMatchesConcrete(ng, &c) {
			return c, true
		}
	}
	return sgoNetGrant{}, false
}
