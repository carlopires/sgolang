#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-netip.py - differential test of std/net/netip against Go's net/netip (D206, SGO-STD-035).

Generates deterministic edge-case and random Addr, AddrPort, and Prefix test vectors, runs one
S-Go program over std/net/netip and one Go program over net/netip, and requires identical output
line by line. Error messages quote inputs with QuoteToASCII (SGO-STD-004); the Go side applies the
same normalization on non-ASCII error strings so ASCII errors are compared verbatim.

    test-std-netip.py [--seed N]
"""

import json
import os
import platform
import random
import subprocess
import sys
import tempfile

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "sgo", "scripts"))
import sgoargs

VERSION = open(os.path.join(ROOT, "sgo", "spec", "VERSION")).read().strip()


def tool_paths():
    goos = {"Darwin": "darwin", "Linux": "linux"}[platform.system()]
    goarch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    sgo = os.path.join(ROOT, "pkg", "tool", f"{goos}_{goarch}", "sgo")
    cache = os.environ.get("SGO_CACHE", os.path.expanduser("~/.cache/sgolang"))
    pinned = json.load(open(os.path.join(ROOT, "sgo", "UPSTREAM.lock.json")))["bootstrap"]["pinned_version"]
    go = os.path.join(cache, "bootstrap", f"{pinned}-{goos}-{goarch}", "go", "bin", "go")
    return sgo, go


def lit(b):
    out = ['"']
    for c in b:
        if c == 0x22:
            out.append('\\"')
        elif c == 0x5C:
            out.append("\\\\")
        elif 0x20 <= c < 0x7F:
            out.append(chr(c))
        else:
            out.append("\\x%02x" % c)
    out.append('"')
    return "".join(out)


def build_vectors(seed):
    rng = random.Random(seed)
    addrs = [
        b"0.0.0.0", b"0.0.0.1", b"127.0.0.1", b"10.0.0.1", b"10.255.255.255",
        b"169.254.0.1", b"169.254.255.255", b"172.15.255.255", b"172.16.0.0",
        b"172.31.255.255", b"172.32.0.0", b"192.168.0.1", b"192.0.2.1",
        b"224.0.0.1", b"224.0.1.1", b"239.255.255.255", b"240.0.0.1", b"255.255.255.255",
        b"::", b"::1", b"::ffff:0.0.0.0", b"::ffff:1.2.3.4", b"::ffff:127.0.0.1",
        b"::ffff:10.0.0.1", b"::ffff:169.254.1.2", b"::ffff:224.0.0.1",
        b"::ffff:255.255.255.255", b"::ffff:0:0", b"::ffff:ffff:ffff",
        b"::ffff:1.2.3.4%eth0", b"fe80::1", b"fe80::1%eth0", b"fe80::1%lo0",
        b"febf::1", b"fec0::1", b"fc00::1", b"fdff:ffff::1", b"fbff::1", b"fe00::1",
        b"ff01::1", b"ff02::1", b"ff02::2", b"ff05::1", b"ff11::1", b"ff12::1",
        b"2001:db8::1", b"2001:0db8:0000:0000:0001:0000:0000:0001",
        b"1:0:0:2:0:0:0:3", b"0:0:1:0:0:2:0:0", b"0:1:0:2:0:3:0:4",
        b"ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", b"::%eth0", b"::1%zone",
        b"0:0:0:0:0:0:0:0", b"0:0:0:0:0:0:0:1", b"1::", b"::1:2:3:4:5:6:7",
        b"1:2:3:4:5:6:7::", b"1:2:3:4:5:6:1.2.3.4", b"::1.2.3.4",
        b"64:ff9b::192.0.2.33", b"1:2:3:4:5:6:7:8",
        # Invalid addresses.
        b"", b" ", b"abc", b"%eth0", b"1", b"1.2", b"1.2.3", b"1.2.3.4.5",
        b"01.2.3.4", b"1.02.3.4", b"1.2.3.00", b"256.0.0.1", b".1.2.3",
        b"1.2.3.", b"1..2.3", b"1.2.3.4a", b"1.2.3.4%eth0", b":", b":::",
        b"::1::2", b"1:2:3:4:5:6:7:8:9", b"1:2:3:4:5:6:7", b"1:2:3:4:5:6:7:8::",
        b"1:2:3:4:5:6::7:8", b"12345::", b"1::%", b"1::g", b"1:2:",
        b"1:2:3:4:5:1.2.3.4", b"1:2:3:4:5:6:7:1.2.3.4", b"::1.2.3.256",
        b"::01.2.3.4", b"::1%eth0\n", b"1.2.3.\xff", b"[::1]",
    ]
    for _ in range(40):
        addrs.append(("%d.%d.%d.%d" % tuple(rng.randint(0, 255) for _ in range(4))).encode())
    for _ in range(40):
        groups = [0 if rng.random() < 0.45 else rng.randint(0, 0xFFFF) for _ in range(8)]
        s = ":".join("%x" % g for g in groups)
        if rng.random() < 0.25:
            s += "%if" + str(rng.randint(0, 3))
        addrs.append(s.encode())

    addrports = [
        b"1.2.3.4:80", b"0.0.0.0:0", b"255.255.255.255:65535", b"1.2.3.4:0080",
        b"[::1]:443", b"[::]:0", b"[::ffff:1.2.3.4]:8080", b"[fe80::1%eth0]:22",
        b"[2001:db8::1]:65535", b"1.2.3.4", b":80", b"1.2.3.4:", b"[::1",
        b"[]:80", b"[1.2.3.4]:80", b"::1:80", b"1.2.3.4:65536", b"1.2.3.4:-1",
        b"1.2.3.4:+80", b"1.2.3.4:abc", b"1.2.3.4:1_0", b"[bad]:80", b"",
        b"1.2.3.4:999999999999999999999", b"[::1%]:80",
    ]
    for _ in range(25):
        ip = "%d.%d.%d.%d" % tuple(rng.randint(0, 255) for _ in range(4))
        addrports.append(("%s:%d" % (ip, rng.randint(0, 65535))).encode())
    for _ in range(25):
        groups = [0 if rng.random() < 0.5 else rng.randint(0, 0xFFFF) for _ in range(8)]
        addrports.append(("[%s]:%d" % (":".join("%x" % g for g in groups), rng.randint(0, 65535))).encode())

    prefixes = [
        b"0.0.0.0/0", b"192.168.1.5/24", b"192.168.1.5/32", b"192.168.1.5/0",
        b"10.1.2.3/8", b"10.0.0.0/16", b"10.1.0.0/16", b"172.16.5.4/12",
        b"255.255.255.255/1", b"255.255.255.255/31", b"255.255.255.255/32",
        b"::/0", b"::1/128", b"::1/127", b"::1/64", b"::1/63", b"::1/65",
        b"2001:db8::1/32", b"2001:db8:1::/48", b"2001:db8::/31",
        b"fe80::1234/10", b"ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff/1",
        b"ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff/64",
        b"ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff/128",
        b"::ffff:192.0.2.1/96", b"::ffff:192.0.2.1/120", b"::ffff:192.0.2.1/128",
        # Invalid prefixes.
        b"", b"1.2.3.4", b"1.2.3.4/", b"1.2.3.4/00", b"1.2.3.4/01",
        b"1.2.3.4/-1", b"1.2.3.4/+1", b"1.2.3.4/33", b"::1/129", b"::1/00",
        b"fe80::1%eth0/64", b"bad/24", b"1.2.3.4/999999999999999999999",
        b"1.2.3.4/1a", b"1.2.3.4/ 8",
    ]
    for _ in range(25):
        ip = "%d.%d.%d.%d" % tuple(rng.randint(0, 255) for _ in range(4))
        prefixes.append(("%s/%d" % (ip, rng.randint(0, 32))).encode())
    for _ in range(25):
        groups = [0 if rng.random() < 0.5 else rng.randint(0, 0xFFFF) for _ in range(8)]
        prefixes.append(("%s/%d" % (":".join("%x" % g for g in groups), rng.randint(0, 128))).encode())

    return addrs, addrports, prefixes


COMMON_BODY = r"""
func appendLine(buf []byte, s string) []byte {
	buf = append(buf, s...)
	return append(buf, '\n')
}

func B(v bool) string {
	if v {
		return "1"
	}
	return "0"
}

func E(err error) string {
	if err == nil {
		return "ok"
	}
	return "err:" + err.Error()
}

func dumpAddr(ip netip.Addr) string {
	s := B(ip.IsValid()) + B(ip.Is4()) + B(ip.Is6()) + B(ip.Is4In6()) +
		B(ip.IsUnspecified()) + B(ip.IsLoopback()) + B(ip.IsMulticast()) +
		B(ip.IsInterfaceLocalMulticast()) + B(ip.IsLinkLocalMulticast()) +
		B(ip.IsLinkLocalUnicast()) + B(ip.IsGlobalUnicast()) + B(ip.IsPrivate()) +
		"|" + strconv.Itoa(ip.BitLen()) +
		"|" + ip.Zone() +
		"|" + ip.String() +
		"|" + ip.StringExpanded() +
		"|" + string(ip.AppendTo([]byte("A:"))) +
		"|" + ip.Unmap().String() +
		"|" + ip.WithZone("z").String() +
		"|" + ip.WithZone("").String() +
		"|" + hex.EncodeToString(ip.AsSlice())
	a16 := ip.As16()
	s += "|" + hex.EncodeToString(a16[:])
	if ip.Is4() || ip.Is4In6() {
		a4 := ip.As4()
		s += "|" + hex.EncodeToString(a4[:])
	}
	if ip.IsValid() {
		s += "|N:" + ip.Next().String() + "|P:" + ip.Prev().String()
	}
	return s
}

func runAll() string {
	buf := []byte{}
	validAddrs := []netip.Addr{}
	validAddrs = append(validAddrs,
		netip.Addr{},
		netip.IPv4Unspecified(),
		netip.IPv6Unspecified(),
		netip.IPv6Loopback(),
		netip.IPv6LinkLocalAllNodes(),
		netip.IPv6LinkLocalAllRouters(),
	)
	for _, raw := range [][]byte{{}, {1, 2, 3}, {10, 20, 30, 40}, {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16}, {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff, 1, 2, 3, 4}, {1, 2, 3, 4, 5}} {
		ip, ok := netip.AddrFromSlice(raw)
		buf = appendLine(buf, "slice:" + B(ok) + ":" + dumpAddr(ip))
	}
	for _, s := range getAddrInputs() {
		ip, err := netip.ParseAddr(s)
		buf = appendLine(buf, "addr:" + E(err) + "|" + dumpAddr(ip))
		if err == nil && len(validAddrs) < 40 {
			validAddrs = append(validAddrs, ip)
		}
		for _, b := range []int{-1, 0, 1, 7, 8, 24, 31, 32, 33, 63, 64, 65, 96, 127, 128, 129} {
			p, perr := ip.Prefix(b)
			buf = appendLine(buf, "apfx:" + strconv.Itoa(b) + ":" + E(perr) + ":" + p.String())
		}
	}
	for i := 0; i < len(validAddrs); i++ {
		for j := 0; j < len(validAddrs); j++ {
			buf = appendLine(buf, "acmp:" + strconv.Itoa(validAddrs[i].Compare(validAddrs[j])) + B(validAddrs[i].Less(validAddrs[j])))
		}
	}

	aps := []netip.AddrPort{}
	aps = append(aps, netip.AddrPort{}, makeAddrPort(netip.Addr{}, 80), makeAddrPort(netip.IPv4Unspecified(), 0), makeAddrPort(netip.IPv6Loopback(), 65535))
	for _, s := range getAddrPortInputs() {
		ap, err := netip.ParseAddrPort(s)
		buf = appendLine(buf, "ap:" + E(err) + "|" + B(ap.IsValid()) + "|" + ap.Addr().String() + "|" + portStr(ap) + "|" + ap.String() + "|" + string(ap.AppendTo([]byte("P:"))))
		if err == nil && len(aps) < 30 {
			aps = append(aps, ap)
		}
	}
	for i := 0; i < len(aps); i++ {
		for j := 0; j < len(aps); j++ {
			buf = appendLine(buf, "apcmp:" + strconv.Itoa(aps[i].Compare(aps[j])))
		}
	}

	pfxs := []netip.Prefix{}
	pfxs = append(pfxs,
		netip.Prefix{},
		netip.PrefixFrom(netip.IPv4Unspecified(), -1),
		netip.PrefixFrom(netip.IPv4Unspecified(), 33),
		netip.PrefixFrom(netip.IPv6Loopback(), 129),
		netip.PrefixFrom(netip.IPv6Loopback().WithZone("eth0"), 64),
	)
	for _, s := range getPrefixInputs() {
		p, err := netip.ParsePrefix(s)
		buf = appendLine(buf, "pfx:" + E(err) + "|" + B(p.IsValid()) + B(p.IsSingleIP()) + "|" + p.Addr().String() + "|" + strconv.Itoa(p.Bits()) + "|" + p.Masked().String() + "|" + p.String() + "|" + string(p.AppendTo([]byte("C:"))))
		if err == nil && len(pfxs) < 35 {
			pfxs = append(pfxs, p)
		}
	}
	for i := 0; i < len(pfxs); i++ {
		p := pfxs[i]
		buf = appendLine(buf, "pfxmeta:" + B(p.IsValid()) + B(p.IsSingleIP()) + "|" + strconv.Itoa(p.Bits()) + "|" + p.Masked().String() + "|" + p.String() + "|" + string(p.AppendTo([]byte("C:"))))
		for j := 0; j < len(validAddrs); j++ {
			buf = appendLine(buf, "contains:" + B(p.Contains(validAddrs[j])))
		}
		for j := 0; j < len(pfxs); j++ {
			buf = appendLine(buf, "pcmp:" + strconv.Itoa(p.Compare(pfxs[j])) + B(p.Overlaps(pfxs[j])))
		}
	}
	return string(buf)
}
"""


def make_inputs(addrs, addrports, prefixes):
    def fn(name, items):
        return f"func {name}() []string {{ return []string{{\n\t" + ",\n\t".join(lit(x) for x in items) + ",\n} }\n"
    return fn("getAddrInputs", addrs) + fn("getAddrPortInputs", addrports) + fn("getPrefixInputs", prefixes)


def make_go(addrs, addrports, prefixes):
    return (
        'package main\n\nimport (\n\t"encoding/hex"\n\t"net/netip"\n\t"os"\n\t"strconv"\n)\n\n'
        + make_inputs(addrs, addrports, prefixes)
        + "func makeAddrPort(ip netip.Addr, port int) netip.AddrPort { return netip.AddrPortFrom(ip, uint16(port)) }\n"
        + "func portStr(ap netip.AddrPort) string { return strconv.Itoa(int(ap.Port())) }\n"
        + COMMON_BODY
        + """
func main() {
	os.Stdout.WriteString(runAll())
}
"""
    )


def make_sgo(addrs, addrports, prefixes):
    return (
        'package main\n\nimport (\n\t"sgo"\n\t"std/encoding/hex"\n\t"std/net/netip"\n\t"std/strconv"\n)\n\n'
        + make_inputs(addrs, addrports, prefixes)
        + "func makeAddrPort(ip netip.Addr, port int) netip.AddrPort { return netip.AddrPortFrom(ip, port) }\n"
        + "func portStr(ap netip.AddrPort) string { return strconv.Itoa(ap.Port()) }\n"
        + COMMON_BODY
        + """
func main(root *sgo.Context) error {
	check root.Stdout().Write(runAll())
	return nil
}
"""
    )


def run(argv, cwd, env=None):
    r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"test-std-netip: {argv[0]} failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r.stdout.splitlines()


def main():
    sgoargs.check(flags={"--seed": "value"})
    seed = 1
    argv = list(sys.argv[1:])
    while argv:
        a = argv.pop(0)
        if a == "--seed":
            seed = int(argv.pop(0))
        elif a.startswith("--seed="):
            seed = int(a.split("=", 1)[1])
    sgo_bin, go_bin = tool_paths()
    addrs, addrports, prefixes = build_vectors(seed)

    with tempfile.TemporaryDirectory() as d:
        sd = os.path.join(d, "s")
        gd = os.path.join(d, "g")
        os.mkdir(sd)
        os.mkdir(gd)
        open(os.path.join(sd, "main.sgo"), "w").write(make_sgo(addrs, addrports, prefixes))
        open(os.path.join(sd, "sgo.mod"), "w").write(f"module example.com/stdnetip\n\nsgo {VERSION}\n")
        open(os.path.join(gd, "main.go"), "w").write(make_go(addrs, addrports, prefixes))
        open(os.path.join(gd, "go.mod"), "w").write("module stdnetip\n\ngo 1.26\n")
        go_env = dict(os.environ, GOTOOLCHAIN="local", GOFLAGS="", GO111MODULE="on")
        got = run([sgo_bin, "run", "."], sd)
        want = run([go_bin, "run", "."], gd, env=go_env)

    bad = 0
    for i in range(max(len(got), len(want))):
        g = got[i] if i < len(got) else "<missing>"
        w = want[i] if i < len(want) else "<missing>"
        if g != w:
            bad += 1
            if bad <= 20:
                print(f"line {i} differs:\n  sgo: {g}\n  go:  {w}")
    print(f"test-std-netip: {len(want)} checks (seed {seed}); {bad} differ")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
