#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-url.py - differential test of std/net/url against Go's net/url (D206, SGO-STD-036).

Compares Parse, ParseRequestURI, ParseQuery, QueryEscape, QueryUnescape, PathEscape, PathUnescape,
User, UserPassword, URL methods (String, Redacted, RequestURI, Hostname, Port, EscapedPath,
EscapedFragment, Query, IsAbs, ResolveReference, Clone), and Values methods against Go's net/url
across edge-case, RFC 3986 reference resolution, hostile, and seeded random inputs.

    test-std-url.py [--seed N]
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
    urls = [
        b"", b"*", b"/", b"//host/path", b"///a/b", b"////a",
        b"http://example.com", b"http://example.com/", b"HTTP://Example.COM:80/a/b?c=1&d=2#frag",
        b"https://user:pass@example.com:443/a%2Fb/c?x=1+2&y=%20#f%23g",
        b"https://user@example.com/path?", b"https://u:p@ss@example.com/",
        b"https://:pass@example.com/", b"https://:@example.com/",
        b"http://[::1]:8080/p", b"http://[2001:db8::1]/",
        b"http://[fe80::1%25en0]:80/", b"http://[fe80::1%25en%200]:80/",
        b"http://[::ffff:192.0.2.1]:80/", b"http://[1.2.3.4]:80/",
        b"http://[::1/p", b"http://a[b]/", b"http://[::1]:bad/",
        b"http://[::1]:/", b"http://example.com:/", b"http://a:b:c/",
        b"postgres://a:1,b:2/db", b"mailto:user@example.com?subject=hi#frag",
        b"opaque:foo/bar?q=1", b"http:/only/path", b"http:///triple",
        b"file:///etc/hosts", b"file://localhost/etc/hosts",
        b"relative/path?q=1#f", b"./a:b/c", b"a:b", b"foo_bar:baz",
        b"://missing-scheme", b"1abc://not-scheme", b"a+b-c.d://host/p",
        b"http://bad host/", b"http://bad%20host/", b"http://good%c3%a9host/",
        b"http://example.com/bad%2", b"http://example.com/bad%zz",
        b"http://example.com/path#bad%2", b"http://user%zz@example.com/",
        b"http://bad\x00ctrl/", b"http://bad\ncrlf/", b"http://bad\x7f/",
        b"http://bad\x01user@host/", b"http://[fe80::1%25bad%0a]:80/",
        b"http://[fe80::1%25%25]:80/", b"http://example.com/a/b/c?x=1??2",
        b"http://example.com/a/b/c??", b"http://example.com/?",
        b"path/with/spaces and %2F slash", b"http://example.com/!$&'()*+,;=:@[]",
        b"http://example.com/#!()*'[]",
    ]
    # RFC 3986 Section 5.4 reference resolution test cases against http://a/b/c/d;p?q
    rfc3986_refs = [
        b"g:h", b"g", b"./g", b"g/", b"/g", b"//g", b"?y", b"g?y", b"#s",
        b"g#s", b"g?y#s", b";x", b"g;x", b"g;x?y#s", b"", b".", b"./",
        b"..", b"../", b"../g", b"../..", b"../../", b"../../g",
        b"../../../g", b"../../../../g", b"/./g", b"/../g", b"g.", b".g",
        b"g..", b"..g", b"./../g", b"./g/.", b"g/./h", b"g/../h",
        b"g;x=1/./y", b"g;x=1/../y", b"g?y/./x", b"g?y/../x",
        b"g#s/./x", b"g#s/../x", b"http:g", b"//g/a/b/c/../d",
    ]
    queries = [
        b"", b"a=1", b"a=1&b=2&a=3", b"a=hello+world&b=a%2Bb%20c",
        b"flag&empty=&=val&&&k=v", b"a=1;b=2", b"a=1&b=%2&c=3",
        b"%zz=1&ok=2", b"k=1&bad=%g0&also=%0g&good=yes",
        b"a=1%202&b=3+4&c=%26%3D%3B",
    ]
    esc_inputs = [
        b"", b"abcXYZ019-_.~", b"hello world+foo/bar?a=b&c=d#e!$'()*,;:@[]<>\"\\ ",
        b"100%25+%20%2F%3F", b"%2", b"%zz", b"%00%ff%7f", b"\x00\x01\x1f\x7f\x80\xff",
        b"a+b%20c/d;e,f?g:h@i&j=k$l",
    ]
    alphabet = [b"a", b"/", b".", b":", b"?", b"#", b"&", b"=", b"+", b"%", b"2", b"0", b"F", b"z", b" ", b";", b"@", b"[", b"]"]
    for _ in range(40):
        s = b"".join(rng.choice(alphabet) for _ in range(rng.randint(1, 14)))
        esc_inputs.append(s)
        queries.append(s)
        urls.append(b"http://example.com/" + s)
    return urls, rfc3986_refs, queries, esc_inputs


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

func dumpURL(u *url.URL) string {
	if u == nil {
		return "nil"
	}
	pw, hasPw := u.User.Password()
	return strconv.QuoteToASCII(u.Scheme) + "|" +
		strconv.QuoteToASCII(u.Opaque) + "|" +
		B(u.User != nil) + ":" + strconv.QuoteToASCII(u.User.Username()) + ":" + B(hasPw) + ":" + strconv.QuoteToASCII(pw) + ":" + strconv.QuoteToASCII(u.User.String()) + "|" +
		strconv.QuoteToASCII(u.Host) + "|" +
		strconv.QuoteToASCII(u.Hostname()) + "|" +
		strconv.QuoteToASCII(u.Port()) + "|" +
		strconv.QuoteToASCII(u.Path) + "|" +
		strconv.QuoteToASCII(u.RawPath) + "|" +
		strconv.QuoteToASCII(u.EscapedPath()) + "|" +
		B(u.OmitHost) + B(u.ForceQuery) + B(u.IsAbs()) + "|" +
		strconv.QuoteToASCII(u.RawQuery) + "|" +
		strconv.QuoteToASCII(u.Query().Encode()) + "|" +
		strconv.QuoteToASCII(u.Fragment) + "|" +
		strconv.QuoteToASCII(u.RawFragment) + "|" +
		strconv.QuoteToASCII(u.EscapedFragment()) + "|" +
		strconv.QuoteToASCII(u.String()) + "|" +
		strconv.QuoteToASCII(u.Redacted()) + "|" +
		strconv.QuoteToASCII(u.RequestURI())
}

func runAll() string {
	buf := []byte{}
	for _, s := range getURLInputs() {
		u, err := url.Parse(s)
		buf = appendLine(buf, "parse:"+E(err)+"|"+dumpURL(u))
		ur, rerr := url.ParseRequestURI(s)
		buf = appendLine(buf, "requri:"+E(rerr)+"|"+dumpURL(ur))
	}

	base, _ := url.Parse("http://a/b/c/d;p?q")
	baseOpaque, _ := url.Parse("mailto:alice@example.com?s=1#top")
	for _, r := range getRefInputs() {
		u1, e1 := base.Parse(r)
		buf = appendLine(buf, "ref:"+E(e1)+"|"+dumpURL(u1))
		u2, e2 := baseOpaque.Parse(r)
		buf = appendLine(buf, "refop:"+E(e2)+"|"+dumpURL(u2))
	}

	// Synthetic URLs exercising String edge cases (colon in rel path, RawPath, non-ASCII host).
	syn := []*url.URL{
		{Scheme: "http", OmitHost: true, Path: "/only/path"},
		{Path: "this:that/foo"},
		{Scheme: "http", Host: "example.com", Path: "no-leading-slash"},
		{Scheme: "http", Host: "example.com", RawPath: "/a%2fb", Path: "/a/b"},
		{Scheme: "http", Host: "example.com", RawPath: "/wrong", Path: "/a/b"},
		{Scheme: "http", Host: "example.com", Path: "*"},
		{Scheme: "http", User: url.User("a:b@c"), Host: "h"},
		{Scheme: "http", User: url.UserPassword("a", "b/c?d"), Host: "h"},
	}
	for _, u := range syn {
		buf = appendLine(buf, "syn:"+dumpURL(u))
	}

	for _, q := range getQueryInputs() {
		v, err := url.ParseQuery(q)
		buf = appendLine(buf, "q:"+E(err)+"|"+strconv.QuoteToASCII(v.Encode())+"|"+B(v.Has("a"))+"|"+strconv.QuoteToASCII(v.Get("a")))
		c := url.Values{}
		for k, vs := range v {
			for _, item := range vs {
				c.Add(k, item)
			}
		}
		c.Add("extra", "1")
		c.Set("a", "override")
		c.Del("b")
		buf = appendLine(buf, "qmod:"+strconv.QuoteToASCII(c.Encode())+"|orig:"+strconv.QuoteToASCII(v.Encode()))
	}

	for _, s := range getEscInputs() {
		qe := url.QueryEscape(s)
		qu, qerr := url.QueryUnescape(s)
		qr, qrerr := url.QueryUnescape(qe)
		pe := url.PathEscape(s)
		pu, perr := url.PathUnescape(s)
		pr, prerr := url.PathUnescape(pe)
		buf = appendLine(buf, "esc:"+strconv.QuoteToASCII(qe)+"|"+E(qerr)+":"+strconv.QuoteToASCII(qu)+"|"+E(qrerr)+":"+B(qr == s)+"|"+strconv.QuoteToASCII(pe)+"|"+E(perr)+":"+strconv.QuoteToASCII(pu)+"|"+E(prerr)+":"+B(pr == s))
	}
	return string(buf)
}
"""


def make_inputs(urls, refs, queries, escs):
    def fn(name, items):
        return f"func {name}() []string {{ return []string{{\n\t" + ",\n\t".join(lit(x) for x in items) + ",\n} }\n"
    return (
        fn("getURLInputs", urls)
        + fn("getRefInputs", refs)
        + fn("getQueryInputs", queries)
        + fn("getEscInputs", escs)
    )


def make_go(urls, refs, queries, escs):
    return (
        'package main\n\nimport (\n\t"net/url"\n\t"os"\n\t"strconv"\n)\n\n'
        + make_inputs(urls, refs, queries, escs)
        + COMMON_BODY
        + "\nfunc main() {\n\tos.Stdout.WriteString(runAll())\n}\n"
    )


def make_sgo(urls, refs, queries, escs):
    return (
        'package main\n\nimport (\n\t"sgo"\n\t"std/net/url"\n\t"std/strconv"\n)\n\n'
        + make_inputs(urls, refs, queries, escs)
        + COMMON_BODY
        + "\nfunc main(root *sgo.Context) error {\n\tcheck root.Stdout().Write(runAll())\n\treturn nil\n}\n"
    )


def run(argv, cwd, env=None):
    r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"test-std-url: {argv[0]} failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    return r.stdout.splitlines()


def main():
    sgoargs.check(flags={"--seed": "value"})
    seed = 1
    argv = list(sys.argv[1:])
    while argv:
        a = argv.pop(0)
        if a == "--seed":
            seed = int(argv.pop(0))
    sgo_bin, go_bin = tool_paths()
    urls, refs, queries, escs = build_vectors(seed)

    with tempfile.TemporaryDirectory() as d:
        sd = os.path.join(d, "s")
        gd = os.path.join(d, "g")
        os.mkdir(sd)
        os.mkdir(gd)
        open(os.path.join(sd, "main.sgo"), "w").write(make_sgo(urls, refs, queries, escs))
        open(os.path.join(sd, "sgo.mod"), "w").write(f"module example.com/stdurl\n\nsgo {VERSION}\n")
        open(os.path.join(gd, "main.go"), "w").write(make_go(urls, refs, queries, escs))
        open(os.path.join(gd, "go.mod"), "w").write("module stdurl\n\ngo 1.26\n")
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
    print(f"test-std-url: {len(want)} checks (seed {seed}); {bad} differ")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
