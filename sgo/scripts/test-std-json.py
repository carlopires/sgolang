#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-json.py - differential test of std/encoding/json against Go's encoding/json (D207, SGO-STD-037).

Compares Valid, Compact, Indent, HTMLEscape, Parse+Marshal, MarshalIndent, and SyntaxError
messages/offsets against Go's encoding/json on RFC 8259 edge cases, Unicode/surrogate pairs,
invalid UTF-8, floats, hostile inputs, and seeded random JSON documents.

    test-std-json.py [--seed N]
"""

import json as pyjson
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
    pinned = pyjson.load(open(os.path.join(ROOT, "sgo", "UPSTREAM.lock.json")))["bootstrap"]["pinned_version"]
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


def rand_json(rng, depth=0):
    if depth >= 3:
        kind = rng.randint(0, 3)
    else:
        kind = rng.randint(0, 5)
    if kind == 0:
        return None
    if kind == 1:
        return rng.choice([True, False])
    if kind == 2:
        return rng.choice([0, -1, 42, 1000000, -999999, round(rng.uniform(-1000, 1000), 3), 1e-7, 1e-5, 1e20, 1e22])
    if kind == 3:
        pieces = ["a", "b", " ", '"', "\\", "/", "<", ">", "&", "\n", "\r", "\t", "\x00", "\x08", "\x0c", "\x1f",
                  "\u00e9", "\u2028", "\u2029", "\U0001f600"]
        return "".join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))
    if kind == 4:
        return [rand_json(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {
        rng.choice(["a", "b", "k1", "z", "a<b", "x\ny", ""]): rand_json(rng, depth + 1)
        for _ in range(rng.randint(0, 4))
    }


def build_vectors(seed):
    rng = random.Random(seed)
    docs = [
        b"null", b"true", b"false", b"0", b"-0", b"1", b"-1", b"42", b"1234567890",
        b"0.0", b"-0.5", b"1.5", b"1e0", b"1E+10", b"1e-7", b"1e-6", b"1e20", b"1e21",
        b"\"\"", b"\"hello\"", b"\"a\\nb\\tc\\rd\\\"e\\\\f\\/g\\bh\\fi\"",
        b"\"\\u0000\\u001f\\u003c\\u003e\\u0026\"",
        b"\"\\uD83D\\uDE00\"", b"\"\\uD800\"", b"\"\\uDC00\"", b"\"\\uD83D\\u0041\"",
        "\"caf\u00e9\u2028\u2029\U0001f600\"".encode("utf-8"),
        b"\"raw\xffbyte\xc0\xafend\"",
        b"[]", b"{}", b"[null, true, false, 0, \"x\", [], {}]",
        b" { \"z\" : 1 , \"a\" : [ 2 , 3 ] , \"m\" : { \"k\" : \"v\" } } \n",
        b"{\"dup\":1,\"dup\":2,\"a\":3}",
        b"{\"<>\":\"a&b\",\"u\":\"\xe2\x80\xa8\xe2\x80\xa9\"}",
        b"  [ 1 , { \"a\" : [ ] , \"b\" : { } } ]  ",
        # Invalid / hostile JSON inputs (ASCII so quoteChar agrees verbatim with Go).
        b"", b"   ", b"{", b"}", b"[", b"]", b"[1,]", b"{\"a\":1,}",
        b"{1:2}", b"{\"a\" 1}", b"{\"a\":}", b"{\"a\":1 \"b\":2}",
        b"[1 2]", b"tru", b"truee", b"fals", b"nul", b"NaN", b"Infinity",
        b"+1", b"01", b"-01", b".5", b"1.", b"1e", b"1e+", b"1e-", b"-",
        b"\"unterminated", b"\"bad\nescape\"", b"\"bad\x00ctrl\"",
        b"\"\\x41\"", b"\"\\a\"", b"\"\\'\"", b"\"\\u123\"", b"\"\\u123g\"",
        b"1 2", b"true false", b"{} []", b"[1}", b"{\"a\":1]",
        b"\"a\" trailing", b"'" , b"`",
    ]
    for _ in range(60):
        docs.append(pyjson.dumps(rand_json(rng)).encode("utf-8"))

    # Float values for FloatValue vs json.Marshal(float64).
    floats = [
        0.0, -0.0, 1.0, -1.0, 0.5, 0.1, 1e-5, 1e-6, 9.99999e-7, 1e-7, 1e-8, 1e-9, 1e-10,
        1e20, 9.999999999999999e20, 1e21, 1e22, 1.7976931348623157e308, 5e-324,
        123456.789, -0.00000123,
    ] + [rng.uniform(-1e6, 1e6) for _ in range(25)]

    # Strings for QuoteString / Marshal(StringValue(s)) vs json.Marshal(string).
    strings = [
        b"", b"hello", b"a\"b\\c/d", b"<script>&</script>",
        b"\x00\x01\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x1f\x20\x7f",
        "\u00e9\u2028\u2029\U0001f600".encode("utf-8"),
        b"\xff\xfe\x80\xc0\xaf\xe2\x82",
    ]
    return docs, floats, strings


def make_inputs(docs, floats, strings):
    def fn(name, items):
        return f"func {name}() []string {{ return []string{{\n\t" + ",\n\t".join(lit(x) for x in items) + ",\n} }\n"
    ffn = "func getFloatInputs() []float64 { return []float64{\n\t" + ",\n\t".join(repr(f) for f in floats) + ",\n} }\n"
    return fn("getDocInputs", docs) + ffn + fn("getStrInputs", strings)


GO_MAIN = r"""
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"strconv"
)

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
	var se *json.SyntaxError
	if errors.As(err, &se) {
		return "syn:" + strconv.FormatInt(se.Offset, 10) + ":" + se.Error()
	}
	return "err:" + err.Error()
}

func main() {
	buf := []byte{}
	for _, s := range getDocInputs() {
		raw := []byte(s)
		buf = appendLine(buf, "valid:"+B(json.Valid(raw)))

		var cb bytes.Buffer
		cerr := json.Compact(&cb, raw)
		cmsg := "ok"
		if cerr != nil {
			cmsg = "err:" + cerr.Error()
		}
		buf = appendLine(buf, "compact:"+cmsg+"|"+strconv.QuoteToASCII(cb.String()))

		var ib bytes.Buffer
		ierr := json.Indent(&ib, raw, ">", "  ")
		buf = appendLine(buf, "indent:"+E(ierr)+"|"+strconv.QuoteToASCII(ib.String()))

		var hb bytes.Buffer
		json.HTMLEscape(&hb, raw)
		buf = appendLine(buf, "html:"+strconv.QuoteToASCII(hb.String()))

		// Parse with UseNumber (preserving exact raw number text) and re-marshal!
		dec := json.NewDecoder(bytes.NewReader(raw))
		dec.UseNumber()
		var v any
		uerr := dec.Decode(&v)
		if uerr == nil {
			// Ensure no trailing tokens (json.Unmarshal behavior).
			if !json.Valid(raw) {
				uerr = json.Unmarshal(raw, &v)
			}
		} else {
			uerr = json.Unmarshal(raw, &v)
		}
		if uerr != nil {
			buf = appendLine(buf, "parse:"+E(uerr))
		} else {
			mb, merr := json.Marshal(v)
			mi, mierr := json.MarshalIndent(v, ">", "  ")
			buf = appendLine(buf, "parse:ok|"+E(merr)+":"+strconv.QuoteToASCII(string(mb))+"|"+E(mierr)+":"+strconv.QuoteToASCII(string(mi)))
		}
	}
	for _, f := range getFloatInputs() {
		b, err := json.Marshal(f)
		buf = appendLine(buf, "flt:"+E(err)+"|"+string(b))
	}
	for _, s := range getStrInputs() {
		b, err := json.Marshal(s)
		buf = appendLine(buf, "str:"+E(err)+"|"+strconv.QuoteToASCII(string(b)))
	}
	os.Stdout.Write(buf)
}
"""


SGO_MAIN = r"""
package main

import (
	"sgo"
	"std/encoding/json"
	"std/strconv"
)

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
	if se, ok := err.(json.SyntaxError); ok {
		return "syn:" + strconv.Itoa(se.Offset) + ":" + se.Error()
	}
	return "err:" + err.Error()
}

func main(root *sgo.Context) error {
	buf := []byte{}
	for _, s := range getDocInputs() {
		raw := []byte(s)
		buf = appendLine(buf, "valid:"+B(json.Valid(raw)))

		cb, cerr := json.Compact(raw)
		cmsg := "ok"
		if cerr != nil {
			cmsg = "err:" + cerr.Error()
		}
		buf = appendLine(buf, "compact:"+cmsg+"|"+strconv.QuoteToASCII(string(cb)))

		ib, ierr := json.Indent(raw, ">", "  ")
		buf = appendLine(buf, "indent:"+E(ierr)+"|"+strconv.QuoteToASCII(string(ib)))

		hb := json.HTMLEscape(raw)
		buf = appendLine(buf, "html:"+strconv.QuoteToASCII(string(hb)))

		v, perr := json.Parse(raw)
		if perr != nil {
			buf = appendLine(buf, "parse:"+E(perr))
		} else {
			mb, merr := json.Marshal(v)
			mi, mierr := json.MarshalIndent(v, ">", "  ")
			buf = appendLine(buf, "parse:ok|"+E(merr)+":"+strconv.QuoteToASCII(string(mb))+"|"+E(mierr)+":"+strconv.QuoteToASCII(string(mi)))
		}
	}
	for _, f := range getFloatInputs() {
		b, err := json.Marshal(json.FloatValue(f))
		buf = appendLine(buf, "flt:"+E(err)+"|"+string(b))
	}
	for _, s := range getStrInputs() {
		b, err := json.Marshal(json.StringValue(s))
		q := json.QuoteString(s)
		if string(b) != q {
			buf = appendLine(buf, "str:quote-mismatch")
		} else {
			buf = appendLine(buf, "str:"+E(err)+"|"+strconv.QuoteToASCII(string(b)))
		}
	}
	check root.Stdout().Write(string(buf))
	return nil
}
"""


def run(argv, cwd, env=None):
    r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"test-std-json: {argv[0]} failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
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
    docs, floats, strings = build_vectors(seed)
    inputs = make_inputs(docs, floats, strings)

    with tempfile.TemporaryDirectory() as d:
        sd = os.path.join(d, "s")
        gd = os.path.join(d, "g")
        os.mkdir(sd)
        os.mkdir(gd)
        open(os.path.join(sd, "main.sgo"), "w").write(SGO_MAIN + "\n" + inputs)
        open(os.path.join(sd, "sgo.mod"), "w").write(f"module example.com/stdjson\n\nsgo {VERSION}\n")
        open(os.path.join(gd, "main.go"), "w").write(GO_MAIN + "\n" + inputs)
        open(os.path.join(gd, "go.mod"), "w").write("module stdjson\n\ngo 1.26\n")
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
    print(f"test-std-json: {len(want)} checks (seed {seed}); {bad} differ")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
