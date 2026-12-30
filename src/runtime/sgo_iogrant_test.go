// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

package runtime_test

import (
	"net/netip"
	"reflect"
	"runtime"
	"testing"
)

// TestSGoParseAddr checks the runtime's endpoint parser against net/netip.
func TestSGoParseAddr(t *testing.T) {
	good := []string{"127.0.0.1:80", "0.0.0.0:65535", "10.1.2.3:1", "[::1]:8080", "[::]:1",
		"[2001:db8::1]:443", "[fe80::1:2:3:4]:9", "[1:2:3:4:5:6:7:8]:22", "[::ffff:102:304]:5", "[1::]:3"}
	bad := []string{"", ":80", "127.0.0.1", "127.0.0.1:", "127.0.0.1:0", "127.0.0.1:65536", "1.2.3:4",
		"1.2.3.4.5:6", "256.0.0.1:1", "a.b.c.d:1", "[::1:80", "[1:2:3:4:5:6:7:8:9]:1", "[1::2::3]:1",
		"[:1]:1", "[1:]:1", "[1:2::3::]:1", "[12345::]:1", "localhost:80", "[::1]:x"}
	for _, a := range good {
		ip, v6, port, ok := runtime.SGoParseAddr(a)
		want := netip.MustParseAddrPort(a)
		if !ok || port != int(want.Port()) || v6 != want.Addr().Is6() || ip != want.Addr().As16() {
			t.Errorf("%q: ok=%v v6=%v port=%d ip=%v, want %v", a, ok, v6, port, ip, want)
		}
	}
	for _, a := range bad {
		if _, _, _, ok := runtime.SGoParseAddr(a); ok {
			t.Errorf("%q accepted", a)
		}
	}
	if got := runtime.SGoFields("dir data rw /a b/c", 4); !reflect.DeepEqual(got, []string{"dir", "data", "rw", "/a b/c"}) {
		t.Errorf("fields: %q", got)
	}
}

// TestSGoGrantPatterns checks W35 CIDR, port wildcard, host wildcard, UDP isolation, and Dialer
// subsumption rules (D215, D216).
func TestSGoGrantPatterns(t *testing.T) {
	parseOK := []string{
		"127.0.0.1:*", "[::1]:*", "127.0.0.0/8:*", "10.0.0.0/8:8080", "0.0.0.0/0:443",
		"[fd00::/8]:*", "[::/0]:443", "example.com:*", "*.example.com:443", "*.example.com:*",
		"*:443", "*:*", "udp:127.0.0.1:4433", "udp:127.0.0.0/8:*", "udp:[::/0]:*",
		"udp:*.example.com:443", "udp:*:443",
		"unix:/run/unweb/handlers/*", "unix:sockets/*", "unix:@runtime/app/*",
	}
	for _, s := range parseOK {
		if !runtime.SGoParseEndpoint(s) {
			t.Errorf("SGoParseEndpoint(%q) = false, want true", s)
		}
	}
	parseBad := []string{
		"10.1.2.3/8:80", "[2001:db8::1/32]:443", "127.0.0.1/33:80", "[::/129]:80",
		"udp:unix:/tmp/a.sock", "*.:443", "*.127.0.0.1:443", "127.0.0.1:0", "127.0.0.1:080",
		"127.0.0.0/08:80",
		"unix:*", "unix:/*", "unix:/a//*", "unix:/a/*/b", "unix:/run/unweb/*.sock", "udp:unix:/tmp/*",
	}
	for _, s := range parseBad {
		if runtime.SGoParseEndpoint(s) {
			t.Errorf("SGoParseEndpoint(%q) = true, want false", s)
		}
	}

	type subCase struct {
		grant, sub string
		want       bool
	}
	for _, tc := range []subCase{
		{"127.0.0.0/8:*", "127.0.0.1:8080", true},
		{"127.0.0.0/8:*", "127.0.0.1:*", true},
		{"127.0.0.0/8:*", "127.0.1.0/24:80", true},
		{"127.0.0.0/8:*", "10.0.0.1:80", false},
		{"127.0.0.0/8:80", "127.0.0.1:80", true},
		{"127.0.0.0/8:80", "127.0.0.1:81", false},
		{"127.0.0.0/8:80", "127.0.0.1:*", false},
		{"[fd00::/8]:*", "[fd12::1]:443", true},
		{"[fd00::/8]:*", "[fe80::1]:443", false},
		{"[fd00::/8]:*", "127.0.0.1:443", false},
		{"*.example.com:443", "a.example.com:443", true},
		{"*.example.com:443", "a.b.example.com:443", true},
		{"*.example.com:443", "*.sub.example.com:443", true},
		{"*.example.com:443", "example.com:443", false},
		{"*.example.com:443", "notexample.com:443", false},
		{"*:443", "example.com:443", true},
		{"*:443", "*.example.com:443", true},
		{"*:443", "127.0.0.1:443", false},
		{"*:*", "example.com:8443", true},
		{"*:*", "*:443", true},
		{"127.0.0.1:*", "udp:127.0.0.1:4433", false},
		{"udp:127.0.0.1:*", "127.0.0.1:4433", false},
		{"udp:127.0.0.0/8:*", "udp:127.0.0.1:4433", true},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/*", true},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/git-http.sock", true},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/sub/a.sock", false},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/..", false},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/.", false},
		{"unix:/run/unweb/handlers/*", "unix:/run/unweb/other/a.sock", false},
		{"unix:/run/unweb/handlers/git-http.sock", "unix:/run/unweb/handlers/*", false},
	} {
		if got := runtime.SGoNetSubsumes(tc.grant, tc.sub); got != tc.want {
			t.Errorf("SGoNetSubsumes(%q, %q) = %v, want %v", tc.grant, tc.sub, got, tc.want)
		}
	}

	if !runtime.SGoNetMatches("unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/git.sock", true, false) {
		t.Error("unix wildcard listen should match direct child")
	}
	if runtime.SGoNetMatches("unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/sub/git.sock", true, false) {
		t.Error("unix wildcard must not match nested subdirectory")
	}
	if runtime.SGoNetMatches("unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/..", true, false) {
		t.Error("unix wildcard must not match ..")
	}
	if runtime.SGoNetMatches("unix:/run/unweb/handlers/*", "unix:/run/unweb/handlers/*", true, false) {
		t.Error("unix wildcard must not match literal *")
	}

	if !runtime.SGoNetMatches("127.0.0.1:*", "127.0.0.1:0", true, false) {
		t.Error("listen 127.0.0.1:* should allow port 0")
	}
	if runtime.SGoNetMatches("127.0.0.1:8080", "127.0.0.1:0", true, false) {
		t.Error("listen 127.0.0.1:8080 must not allow port 0")
	}
	if runtime.SGoNetMatches("127.0.0.1:*", "127.0.0.1:0", false, false) {
		t.Error("connect 127.0.0.1:* must not allow port 0")
	}
	if !runtime.SGoNetMatches("udp:0.0.0.0/0:*", "203.0.113.5:51234", false, true) {
		t.Error("udp connect 0.0.0.0/0:* should match arbitrary IPv4 peer")
	}
}
