// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/netip"
	"regexp"
	"slices"
	"strings"
)

// File and network grants of the main sgo.mod (W09, D52, D57; W35, D215, D216):
//
//	grant dir NAME PATH ro|rw
//	grant dir config|state|cache ro|rw     (a per-user application directory, D182)
//	grant env NAME | PREFIX*               (an environment variable or prefix, D180)
//	grant path args ro|rw                  (the paths named as arguments, D181)
//	grant connect [udp:]ENDPOINT | unix:PATH
//	grant listen  [udp:]ENDPOINT | unix:PATH
//
// where ENDPOINT is IP:PORT, IP:*, CIDR:PORT, CIDR:*, or (connect only) HOST:PORT, HOST:*,
// *.DOMAIN:PORT, *.DOMAIN:*, *:PORT, *:*. IPv6 literals and IPv6 CIDRs are bracketed
// ([::1]:443, [fd00::/8]:*). Non-zero host bits in a CIDR are rejected.
//
// The driver keeps them in canonical form, sorted. The linker records the text for the runtime
// (-sgoiogrants), and the build ID names its digest (/io=).

var grantName = regexp.MustCompile(`^[a-z][a-z0-9_-]{0,31}$`)

// envName is the form of an environment grant (D180): a portable variable name, or a prefix of one
// followed by '*'.
var envName = regexp.MustCompile(`^[A-Z_][A-Z0-9_]{0,63}\*?$`)

// appName is the form of an application name (D182): one path element, portable on every target.
var appName = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,63}$`)

// appDirKinds are the per-user application directories a grant may name without a path (D182).
var appDirKinds = []string{"config", "state", "cache"}

// defaultApp sets the application name from the module path if sgo.mod has no "app" line.
func (m *module) defaultApp() error {
	if m.app != "" {
		return nil
	}
	last := m.path[strings.LastIndex(m.path, "/")+1:]
	if !appName.MatchString(last) {
		return &toolErr{m.pathAt, "SGO_E_USAGE", fmt.Sprintf("module path element %q is not an application name; add \"app NAME\" to sgo.mod for its per-user directories (D182)", last), 2}
	}
	m.app = last
	return nil
}

// resolveAppDirs gives each application directory grant its application: the placeholder "@KIND"
// becomes "@KIND/APP", which the runtime resolves under the platform convention (sgo_appdir.go).
// The application is "app NAME", else the last element of the module path.
func (m *module) resolveAppDirs() error {
	for i, g := range m.ioGrants {
		f := strings.Fields(g)
		if f[0] != "dir" || !strings.HasPrefix(f[3], "@") {
			continue
		}
		if err := m.defaultApp(); err != nil {
			return err
		}
		m.ioGrants[i] = g + "/" + m.app
	}
	for i, g := range m.ioGrants { // application sockets: unix:@runtime/NAME -> unix:@runtime/APP/NAME
		if !strings.Contains(g, " unix:@runtime/") {
			continue
		}
		if err := m.defaultApp(); err != nil {
			return err
		}
		m.ioGrants[i] = strings.Replace(g, " unix:@runtime/", " unix:@runtime/"+m.app+"/", 1)
	}
	slices.Sort(m.ioGrants)
	return nil
}

// maxUnixPath is the portable limit of a Unix socket path: sun_path is 104 bytes on darwin,
// including the terminating NUL.
const maxUnixPath = 103

// parseIOGrant handles a grant line for a directory or an endpoint (fields[1] is dir, connect,
// or listen); it reports whether the line was one.
func (m *module) parseIOGrant(fields []string, text, at string) (bool, error) {
	usage := func(msg string) error { return &toolErr{at, "SGO_E_USAGE", msg + " (D52)", 2} }
	switch fields[1] {
	case "dir":
		if len(fields) == 4 && slices.Contains(appDirKinds, fields[2]) && (fields[3] == "ro" || fields[3] == "rw") {
			// A per-user application directory (D182): its path is resolved by the runtime.
			for _, g := range m.ioGrants {
				if f := strings.Fields(g); f[0] == "dir" && f[1] == fields[2] {
					return true, usage(fmt.Sprintf("directory grant %s is declared twice", fields[2]))
				}
			}
			m.ioGrants = append(m.ioGrants, "dir "+fields[2]+" "+fields[3]+" @"+fields[2])
			break
		}
		if len(fields) != 5 || (fields[4] != "ro" && fields[4] != "rw") {
			return true, usage(fmt.Sprintf("%q: a directory grant is \"grant dir NAME PATH ro|rw\" or \"grant dir config|state|cache ro|rw\" (D182)", text))
		}
		name, path := fields[2], fields[3]
		if !grantName.MatchString(name) {
			return true, usage(fmt.Sprintf("directory grant name %q must be a lower-case letter followed by at most 31 of [a-z0-9_-]", name))
		}
		if strings.ContainsRune(path, 0) {
			return true, usage("a directory grant path contains NUL")
		}
		if strings.HasPrefix(path, "@") {
			return true, usage("a directory grant path cannot start with @ (reserved for per-user application directories, D182)")
		}
		for _, g := range m.ioGrants {
			if f := strings.Fields(g); f[0] == "dir" && f[1] == name {
				return true, usage(fmt.Sprintf("directory grant %s is declared twice", name))
			}
		}
		m.ioGrants = append(m.ioGrants, "dir "+name+" "+fields[4]+" "+path)
	case "path":
		if len(fields) != 4 || fields[2] != "args" || (fields[3] != "ro" && fields[3] != "rw") {
			return true, &toolErr{at, "SGO_E_USAGE", fmt.Sprintf("%q: an argument path grant is \"grant path args ro|rw\" (D181)", text), 2}
		}
		for _, g := range m.ioGrants {
			if strings.HasPrefix(g, "args ") {
				return true, &toolErr{at, "SGO_E_USAGE", "the argument paths are granted twice (D181)", 2}
			}
		}
		m.ioGrants = append(m.ioGrants, "args "+fields[3])
	case "env":
		if len(fields) != 3 || !envName.MatchString(fields[2]) {
			return true, &toolErr{at, "SGO_E_USAGE", fmt.Sprintf("%q: an environment grant is \"grant env NAME\" or \"grant env PREFIX*\", NAME of [A-Z0-9_] not starting with a digit (D180)", text), 2}
		}
		line := "env " + fields[2]
		if slices.Contains(m.ioGrants, line) {
			return true, &toolErr{at, "SGO_E_USAGE", fmt.Sprintf("%s is granted twice (D180)", line), 2}
		}
		m.ioGrants = append(m.ioGrants, line)
	case "connect", "listen":
		if len(fields) != 3 {
			return true, usage(fmt.Sprintf("%q: an endpoint grant is \"grant %s [udp:]ENDPOINT\" or \"grant %s unix:PATH\"", text, fields[1], fields[1]))
		}
		canon, errMsg := parseNetEndpoint(fields[2], fields[1] == "listen")
		if errMsg != "" {
			return true, usage(errMsg)
		}
		line := fields[1] + " " + canon
		if slices.Contains(m.ioGrants, line) {
			return true, usage(fmt.Sprintf("%s is granted twice", line))
		}
		m.ioGrants = append(m.ioGrants, line)
	default:
		return false, nil
	}
	slices.Sort(m.ioGrants)
	return true, nil
}

// ioDigest is the build ID component of the I/O grants: the first 16 hex digits of the SHA-256
// of their canonical text, or "" when there are none.
func ioDigest(grants []string) string {
	if len(grants) == 0 {
		return ""
	}
	sum := sha256.Sum256([]byte(strings.Join(grants, "\n")))
	return hex.EncodeToString(sum[:8])
}

// parseNetEndpoint validates and canonicalizes a network grant endpoint (D57, D60, D145, D182,
// D215, D216): optional "udp:" prefix, unix:PATH (TCP/Unix only), IP:PORT, IP:*, CIDR:PORT,
// CIDR:*, or (connect only) HOST:PORT, HOST:*, *.DOMAIN:PORT, *.DOMAIN:*, *:PORT, *:*.
func parseNetEndpoint(raw string, isListen bool) (string, string) {
	udpPrefix := ""
	s := raw
	if rest, ok := strings.CutPrefix(s, "udp:"); ok {
		udpPrefix = "udp:"
		s = rest
	}
	if path, ok := strings.CutPrefix(s, "unix:"); ok {
		if udpPrefix != "" {
			return "", fmt.Sprintf("%q: Unix datagram sockets are not admitted (D216)", raw)
		}
		if path == "" || len(path) > maxUnixPath || strings.ContainsRune(path, 0) {
			return "", fmt.Sprintf("%q is not a Unix socket endpoint (unix:PATH or unix:DIR/* with a path of 1 to %d bytes, D60, D220)", raw, maxUnixPath)
		}
		if strings.ContainsRune(path, '*') {
			if !strings.HasSuffix(path, "/*") {
				return "", fmt.Sprintf("%q: Unix socket wildcard must have the form unix:DIR/* or unix:@runtime/* (D220)", raw)
			}
			dir := path[:len(path)-2]
			if dir == "" || strings.HasSuffix(dir, "/") || strings.ContainsRune(dir, '*') {
				return "", fmt.Sprintf("%q: Unix socket wildcard must have the form unix:DIR/* or unix:@runtime/* with a non-empty directory (D220)", raw)
			}
			if strings.HasPrefix(dir, "@") && dir != "@runtime" {
				return "", fmt.Sprintf("%q: an application socket wildcard must be unix:@runtime/* (D182, D220)", raw)
			}
			return "unix:" + path, ""
		}
		if rest, app := strings.CutPrefix(path, "@"); app {
			name, ok := strings.CutPrefix(rest, "runtime/")
			if !ok || !appName.MatchString(name) {
				return "", fmt.Sprintf("%q: an application socket is unix:@runtime/NAME or unix:@runtime/*, with NAME one file name of [a-z0-9._-] (D182, D220)", raw)
			}
		}
		return "unix:" + path, ""
	}
	i := strings.LastIndexByte(s, ':')
	if i <= 0 || i == len(s)-1 {
		return "", fmt.Sprintf("%q is not a valid endpoint (IP:PORT, CIDR:PORT, IP:*, CIDR:*, or connect HOST:PORT / *.DOMAIN:PORT / *:PORT, D57, D145, D215)", raw)
	}
	hostPart, portPart := s[:i], s[i+1:]
	if portPart != "*" {
		if portPart[0] == '0' || len(portPart) > 5 {
			return "", fmt.Sprintf("%q has an invalid port (must be 1-65535 without leading zeros, or *, D57, D215)", raw)
		}
		n := 0
		for _, c := range portPart {
			if c < '0' || c > '9' {
				return "", fmt.Sprintf("%q has an invalid port (must be 1-65535 without leading zeros, or *, D57, D215)", raw)
			}
			n = n*10 + int(c-'0')
		}
		if n < 1 || n > 65535 {
			return "", fmt.Sprintf("%q has an invalid port (must be 1-65535 without leading zeros, or *, D57, D215)", raw)
		}
	}
	if hostPart == "*" {
		if isListen {
			return "", fmt.Sprintf("%q: a listen grant names an IP, CIDR, or unix:PATH, not a host name (D145, D215)", raw)
		}
		return udpPrefix + "*:" + portPart, ""
	}
	if strings.HasPrefix(hostPart, "*.") {
		if isListen {
			return "", fmt.Sprintf("%q: a listen grant names an IP, CIDR, or unix:PATH, not a host name (D145, D215)", raw)
		}
		suffix := hostPart[2:]
		if len(suffix) > 251 || !isValidHostName(suffix) {
			return "", fmt.Sprintf("%q is not a valid wildcard host endpoint (*.DOMAIN:PORT or *.DOMAIN:*, D215)", raw)
		}
		return udpPrefix + "*." + suffix + ":" + portPart, ""
	}
	if strings.HasPrefix(hostPart, "[") {
		if !strings.HasSuffix(hostPart, "]") {
			return "", fmt.Sprintf("%q is not a valid IPv6 endpoint ([IPv6]:PORT, [IPv6]:*, [IPv6/BITS]:PORT, or [IPv6/BITS]:*, D57, D215)", raw)
		}
		inner := hostPart[1 : len(hostPart)-1]
		if strings.Contains(inner, "/") {
			p, err := netip.ParsePrefix(inner)
			if err != nil || !p.Addr().Is6() || p.Addr().Is4In6() || p.Addr().Zone() != "" {
				return "", fmt.Sprintf("%q is not a valid IPv6 CIDR endpoint ([IPv6/BITS]:PORT or [IPv6/BITS]:*, not IPv4-mapped, no zone, D215)", raw)
			}
			if p.Masked() != p {
				return "", fmt.Sprintf("%q: CIDR grant has non-zero host bits; write %s[%s]:%s (D215)", raw, udpPrefix, p.Masked().String(), portPart)
			}
			return udpPrefix + "[" + p.String() + "]:" + portPart, ""
		}
		a, err := netip.ParseAddr(inner)
		if err != nil || !a.Is6() || a.Is4In6() || a.Zone() != "" {
			return "", fmt.Sprintf("%q is not a valid IPv6 endpoint ([IPv6]:PORT or [IPv6]:*, not IPv4-mapped, no zone, D57, D215)", raw)
		}
		return udpPrefix + "[" + a.String() + "]:" + portPart, ""
	}
	if strings.Contains(hostPart, "/") {
		p, err := netip.ParsePrefix(hostPart)
		if err != nil || !p.Addr().Is4() {
			return "", fmt.Sprintf("%q is not a valid IPv4 CIDR endpoint (A.B.C.D/BITS:PORT or A.B.C.D/BITS:*, D215)", raw)
		}
		if p.Masked() != p {
			return "", fmt.Sprintf("%q: CIDR grant has non-zero host bits; write %s%s:%s (D215)", raw, udpPrefix, p.Masked().String(), portPart)
		}
		return udpPrefix + p.String() + ":" + portPart, ""
	}
	if a, err := netip.ParseAddr(hostPart); err == nil && a.Is4() {
		return udpPrefix + a.String() + ":" + portPart, ""
	}
	if isValidHostName(hostPart) {
		if isListen {
			return "", fmt.Sprintf("%q: a listen grant names an IP, CIDR, or unix:PATH, not a host name (D145, D215)", raw)
		}
		return udpPrefix + hostPart + ":" + portPart, ""
	}
	return "", fmt.Sprintf("%q is not an IP:PORT, CIDR:PORT, wildcard, or lower-case HOST:PORT endpoint (D57, D145, D215)", raw)
}

// isValidHostName checks a canonical host name (D145): dot-separated labels of [a-z0-9-] of 1 to
// 63 bytes not starting or ending with '-', 253 bytes in all, with at least one letter or '-'.
func isValidHostName(host string) bool {
	if host == "" || len(host) > 253 {
		return false
	}
	letter := false
	for _, l := range strings.Split(host, ".") {
		if l == "" || len(l) > 63 || l[0] == '-' || l[len(l)-1] == '-' {
			return false
		}
		for _, c := range l {
			switch {
			case c >= 'a' && c <= 'z', c == '-':
				letter = true
			case c >= '0' && c <= '9':
			default:
				return false
			}
		}
	}
	return letter
}
