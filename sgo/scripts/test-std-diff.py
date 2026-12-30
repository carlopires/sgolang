#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-diff.py - differential test of the standard library against Go's (D125, SGO-STD-*).

Generates seeded inputs (edge cases, and random strings including invalid UTF-8), writes two
programs from one list of test snippets - a Go program calling Go's packages, and an S-Go program
calling std/ - builds and runs both, and requires their outputs to be identical line by line.
Each snippet prints one line. Documented deviations are encoded on the Go side: library error
messages quote their input with QuoteToASCII (SGO-STD-004), ParseInt has no bitSize, and the case
functions are ASCII-only (D122).

    test-std-diff.py [--seed N] [--strings N]
"""

import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "sgo", "scripts"))
VERSION = open(os.path.join(ROOT, "sgo", "spec", "VERSION")).read().strip()


def tool_paths():
    import platform
    goos = {"Darwin": "darwin", "Linux": "linux"}[platform.system()]
    goarch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    sgo = os.path.join(ROOT, "pkg", "tool", f"{goos}_{goarch}", "sgo")
    import json
    cache = os.environ.get("SGO_CACHE", os.path.expanduser("~/.cache/sgolang"))
    pinned = json.load(open(os.path.join(ROOT, "sgo", "UPSTREAM.lock.json")))["bootstrap"]["pinned_version"]
    # The pinned bootstrap toolchain (sgo/scripts/lib.sh), never a Go found on PATH.
    go = os.path.join(cache, "bootstrap", f"{pinned}-{goos}-{goarch}", "go", "bin", "go")
    return sgo, go


def lit(b):
    """A string literal valid in both Go and S-Go for the bytes b."""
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


EDGE = [b"", b" ", b"a", b"ab", b"abc", b"aaa", b",", b"a,b,,c", b"0", b"-0", b"+5", b"0x1F", b"0X_1f",
        b"0b101", b"0o17", b"017", b"1_000", b"_1", b"1__0", b"9223372036854775807", b"-9223372036854775808",
        b"9223372036854775808", b"-9223372036854775809", b"18446744073709551615", b"18446744073709551616",
        b"9223372036854775808x", b"99999999999999999999x", b"zz", b"Zz", b"true", b"True", b"tRUE", b"1", b"F",
        "h\u00e9llo".encode(), "\u00e9\u00e9a\u00e9".encode(), b"\xff", b"a\xffb", b"\xe2\x82", b"\xe2\x82\xac",
        b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xc0\xaf", "\U0001F600!".encode(), b" \t\n x \r", "\u3000y\u2028".encode(),
        b"\xc2\x85z\xc2\xa0", b'"q"', b"'a'", b"'\\''", b'"\\x41\\u00e9\\n"', b'"\\777"', b"`raw\r`", b"'ab'", b"''",
        b'"\\uD800"', b'"\\U00110000"', b'"a\nb"', b'"\\q"', b"\"\xff\"", b"'\xff'", b"\x00\x01\x7f"]


def random_strings(rng, n):
    alphabet = [b"a", b"b", b",", b" ", b"0", b"1", b"x", b"_", b"-", "\u00e9".encode(), "\u3000".encode(),
                "\U0001F600".encode(), b"\xff", b"\xe2", b"\x82", b"\t", b'"', b"\\"]
    out = []
    for _ in range(n):
        k = rng.randint(0, 8)
        out.append(b"".join(rng.choice(alphabet) for _ in range(k)))
    return out


def float_bits(rng):
    """Interesting float64 bit patterns (as signed int): specials, boundaries, and random values."""
    import struct
    def b(f):
        return struct.unpack("<q", struct.pack("<d", f))[0]
    fs = [0.0, -0.0, 1.0, -1.0, 0.1, 0.5, 2.5, 1e23, 5e-324, 2.2250738585072014e-308, 1.7976931348623157e308,
          123456789.0, 1e21, 1e20, 0.000123, 9.5, 0.95, 99.5, 1234.5678, 1e-7, 1 / 3]
    fs += [rng.uniform(-1000, 1000) for _ in range(30)] + [round(rng.uniform(-100, 100), 2) for _ in range(20)]
    out = [b(f) for f in fs] + [0x7FF0000000000000, -0x10000000000000, 0x7FF8000000000000]
    out += [rng.getrandbits(63) * rng.choice([1, -1]) for _ in range(30)]
    return [v for v in out if (v & 0x7FF0000000000000) != 0x7FF0000000000000 or v in (0x7FF0000000000000, -0x10000000000000, 0x7FF8000000000000)]


FLOATS = []


def snippets(rng, strs):
    """Pairs (go, sgo) of statement snippets; each prints exactly one line through ln."""
    FLOATS[:] = float_bits(rng)
    T = []

    def both(code):
        T.append((code, code))

    for s in strs:
        a = lit(s)
        both(f"r, n := utf8.DecodeRuneInString({a}); ln(I(int(r)) + \",\" + I(n))")
        both(f"r, n := utf8.DecodeLastRuneInString({a}); ln(I(int(r)) + \",\" + I(n))")
        both(f"ln(I(utf8.RuneCountInString({a})) + B(utf8.ValidString({a})) + B(utf8.FullRuneInString({a})))")
        both(f"ln(Q(strings.TrimSpace({a})) + QL(strings.Fields({a})))")
        T.append((f"ln(Q(goUpper({a})) + Q(goLower({a})))", f"ln(Q(strings.ToUpperASCII({a})) + Q(strings.ToLowerASCII({a})))"))
        both(f"ln(Q(strconv.QuoteToASCII({a})))")
        both(f"v, err := strconv.Unquote({a}); ln(Q(v) + E(err))")
        both(f"v, err := strconv.Unquote(strconv.QuoteToASCII({a})); ln(Q(v) + E(err))")
        both(f"v, err := strconv.ParseBool({a}); ln(B(v) + E(err))")
        both(f"v, err := strconv.Atoi({a}); ln(I(v) + E(err))")
        for base in (0, 2, 8, 10, 16, 36, 1, 37):
            T.append((f"v, err := strconv.ParseInt({a}, {base}, 64); ln(I(int(v)) + E(err))",
                      f"v, err := strconv.ParseInt({a}, {base}); ln(I(v) + E(err))"))
            T.append((f"v, err := strconv.ParseUint({a}, {base}, 64); ln(U(v) + E(err))",
                      f"v, err := strconv.ParseUint({a}, {base}); ln(U(v) + E(err))"))
        both(f"b := bytes.TrimSpace([]byte({a})); ln(B(b == nil) + Q(string(b)))")
        both(f"ln(U(uint64(crc32.ChecksumIEEE([]byte({a})))) + U(uint64(crc32.Checksum([]byte({a}), crc32.MakeTable(crc32.Koopman)))))")
        T.append((f"ln(U(uint64(crc32.Checksum([]byte({a}), crc32.MakeTable(crc32.Castagnoli)))))",
                  f"ln(U(uint64(crc32.ChecksumCastagnoli([]byte({a})))))"))
        T.append((f"h32 := fnv.New32(); h32.Write([]byte({a})); h32a := fnv.New32a(); h32a.Write([]byte({a})); h64 := fnv.New64(); h64.Write([]byte({a})); h64a := fnv.New64a(); h64a.Write([]byte({a})); ln(U(uint64(h32.Sum32())) + U(uint64(h32a.Sum32())) + U(h64.Sum64()) + U(h64a.Sum64()))",
                  f"ln(U(uint64(fnv.Sum32([]byte({a})))) + U(uint64(fnv.Sum32a([]byte({a})))) + U(fnv.Sum64([]byte({a}))) + U(fnv.Sum64a([]byte({a}))))"))
        T.append((f"uv, un := binary.Uvarint([]byte({a})); sv, sn := binary.Varint([]byte({a})); ln(U(uv) + I(un) + I(int(sv)) + I(sn))",
                  f"uv, un := binary.Uvarint([]byte({a})); sv, sn := binary.Varint([]byte({a})); ln(U(uv) + I(un) + I(sv) + I(sn))"))
        both(f"ln(QBL(bytes.Split([]byte({a}), []byte(\",\"))) + QBL(bytes.Split([]byte({a}), []byte(\"\"))))")
    pairs = []
    for _ in range(len(strs) * 2):
        s = rng.choice(strs)
        if s and rng.random() < 0.5:
            i = rng.randint(0, len(s))
            j = rng.randint(i, len(s))
            t = s[i:j]
        else:
            t = rng.choice(strs)
        pairs.append((s, t))
    for s, t in pairs:
        a, b = lit(s), lit(t)
        both(f"ln(I(strings.Index({a}, {b})) + I(strings.LastIndex({a}, {b})) + I(strings.IndexAny({a}, {b})) + I(strings.LastIndexAny({a}, {b})) + I(strings.Count({a}, {b})))")
        both(f"ln(B(strings.Contains({a}, {b})) + B(strings.HasPrefix({a}, {b})) + B(strings.HasSuffix({a}, {b})))")
        for n in (-1, 0, 1, 2, 3):
            both(f"ln(QL(strings.SplitN({a}, {b}, {n})))")
        for n in (-1, 1, 2):
            both(f"ln(Q(strings.Replace({a}, {b}, \"<>\", {n})))")
        both(f"ln(Q(strings.Trim({a}, {b})) + Q(strings.TrimLeft({a}, {b})) + Q(strings.TrimRight({a}, {b})))")
        both(f"x, y, ok := strings.Cut({a}, {b}); ln(Q(x) + Q(y) + B(ok))")
        both(f"ln(Q(strings.Join(strings.Split({a}, {b}), \"|\")))")
        T.append((f"ln(B(goEqualFold({a}, {b})))", f"ln(B(strings.EqualFoldASCII({a}, {b})))"))
        both(f"ln(B(bytes.Equal([]byte({a}), []byte({b}))) + I(bytes.Compare([]byte({a}), []byte({b}))) + I(bytes.Index([]byte({a}), []byte({b}))) + I(bytes.Count([]byte({a}), []byte({b}))))")
        r = rng.choice([0x61, 0x2C, 0xE9, 0xFFFD, 0x1F600, 0xD800])
        both(f"ln(I(strings.IndexRune({a}, {r})))")
    for _ in range(200):
        v = rng.choice([0, 1, -1, 2**63 - 1, -2**63, rng.randint(-2**63, 2**63 - 1), rng.randint(-1000, 1000)])
        base = rng.randint(2, 36)
        vl = "(-9223372036854775807 - 1)" if v == -2**63 else str(v)
        T.append((f"ln(strconv.FormatInt(int64({vl}), {base}) + strconv.Itoa({vl}))",
                  f"ln(strconv.FormatInt({vl}, {base}) + strconv.Itoa({vl}))"))
    for _ in range(200):
        u = rng.choice([0, 1, 127, 128, 2**32 - 1, 2**32, 2**63 - 1, 2**63, 2**64 - 1, rng.randint(0, 2**64 - 1)])
        base = rng.randint(2, 36)
        T.append((f"var u uint64 = {u}; ln(strconv.FormatUint(u, {base}))",
                  f"var u uint64 = {u}; ln(strconv.FormatUint(u, {base}))"))
        T.append((f"var u uint64 = {u}; eb := binary.AppendUvarint(nil, u); gv, gn := binary.Uvarint(eb); ln(Q(string(eb)) + U(gv) + I(gn))",
                  f"var u uint64 = {u}; eb := binary.AppendUvarint(nil, u); gv, gn := binary.Uvarint(eb); ln(Q(string(eb)) + U(gv) + I(gn))"))
    for _ in range(200):
        v = rng.choice([0, 1, -1, 63, -64, 64, -65, 2**63 - 1, -2**63, rng.randint(-2**63, 2**63 - 1)])
        vl = "(-9223372036854775807 - 1)" if v == -2**63 else str(v)
        T.append((f"eb := binary.AppendVarint(nil, int64({vl})); gv, gn := binary.Varint(eb); ln(Q(string(eb)) + I(int(gv)) + I(gn))",
                  f"eb := binary.AppendVarint(nil, {vl}); gv, gn := binary.Varint(eb); ln(Q(string(eb)) + I(gv) + I(gn))"))
    for _ in range(60):
        n = rng.randint(0, 40)
        xs = [rng.randint(-5, 5) for _ in range(n)]
        ss = [lit(rng.choice(strs)) for _ in range(n)]
        il = "[]int{" + ", ".join(map(str, xs)) + "}"
        sl = "[]string{" + ", ".join(ss) + "}"
        both(f"x := {il}; sort.Ints(x); y := {sl}; sort.Strings(y); ln(IL(x) + QL(y) + I(sort.SearchInts(x, 1)) + I(sort.SearchStrings(y, \"b\")))")
        k = rng.randint(1, 5)
        T.append((f"ln(IL(goPerm({n}, {k})))", f"ln(IL(sort.Perm({n}, func(i, j int) bool {{ return i%{k} < j%{k} }})))"))
    # std/strconv floats (D193): FormatFloat in every format and precision, and ParseFloat of
    # generated texts (decimal, hex, special values, and malformed ones).
    for _ in range(400):
        b = rng.choice(FLOATS)
        f = rng.choice("eEfgGbxX")
        p = rng.choice([-1, 0, 1, 2, 3, 6, 10, 17, 25])
        T.append((f"ln(Q(strconv.FormatFloat(FV({b}), '{f}', {p}, 64)))", f"ln(Q(strconv.FormatFloat(FV({b}), '{f}', {p})))"))
    for _ in range(400):
        t = rng.choice(["", "-", "+"]) + rng.choice([
            str(rng.randint(0, 10**rng.randint(1, 25))) + "." + str(rng.randint(0, 10**rng.randint(0, 20))) + "e" + str(rng.randint(-330, 320)),
            str(rng.random() * 10**rng.randint(-20, 20)), "0x1.%xp%d" % (rng.getrandbits(52), rng.randint(-1080, 1030)),
            rng.choice(["inf", "Infinity", "nan", "1e", "1_0.5", "_1", "0x1p", ".", "1.2.3", "1e400", "4.9e-324", "2.4703282292062328e-324"])])
        T.append((f"f, err := strconv.ParseFloat({lit(t.encode())}, 64); ln(Q(strconv.FormatFloat(f, 'b', -1, 64)) + E(err))",
                  f"f, err := strconv.ParseFloat({lit(t.encode())}); ln(Q(strconv.FormatFloat(f, 'b', -1)) + E(err))"))
    # std/fmt (SGO-STD-009): random formats over int, string, and bool arguments. %q is S-Go's
    # QuoteToASCII form, which is Go's %+q; %c and %q of an int use printable ASCII.
    for _ in range(300):
        gof, sgf, gargs, sargs = "", "", [], []
        for _ in range(rng.randint(0, 4)):
            pre = rng.choice(["", "x=", " ", "|", "é"])
            gof += pre
            sgf += pre
            kind = rng.choice(["int", "int", "str", "bool", "chr", "float", "float"])
            if kind == "float":
                ga = "FV(%d)" % rng.choice(FLOATS)
                verb = rng.choice("vfeEgGFbxX")
            elif kind == "int":
                v = rng.choice([0, 7, -3, 255, -255, 2**63 - 1, rng.randint(-10**6, 10**6)])
                verb = rng.choice("dvx")
                ga = str(v)
            elif kind == "chr":
                v = rng.randint(32, 126)
                verb = rng.choice("cq")
                ga = str(v)
            elif kind == "str":
                ga = lit(rng.choice(strs[:40]))
                verb = rng.choice("svqx")
            else:
                ga = rng.choice(["true", "false"])
                verb = rng.choice("tv")
            if rng.random() < 0.1:
                verb = rng.choice("dst")  # possibly a verb the type does not take
            flags = rng.choice(["", "", "-", "0", "+", "-+", "0+"])
            width = rng.choice(["", "", "3", "8", "12"])
            prec = rng.choice(["", "", "", ".0", ".1", ".3", ".8", ".20"])
            gq = "+" if verb == "q" and "+" not in flags else ""
            gof += "%" + flags + gq + width + prec + verb
            sgf += "%" + flags + width + prec + verb
            gargs.append(ga)
            sargs.append(ga)
        if rng.random() < 0.1:
            gof += " 100%%"; sgf += " 100%%"
        r = rng.random()
        if r < 0.05:
            gof += " %d"; sgf += " %d"  # MISSING
        elif r < 0.1:
            gargs.append("1"); sargs.append("1")  # EXTRA
        elif r < 0.12:
            gof += " %"; sgf += " %"  # NOVERB
        gsep = ", " if gargs else ""
        T.append((f"ln(Q(fmt.Sprintf({lit(gof.encode())}{gsep}{', '.join(gargs)})))",
                  f"ln(Q(fmt.Sprintf({lit(sgf.encode())}, []any{{{', '.join(sargs)}}})))"))
    # std/time (SGO-STD-010): durations formatted, and texts parsed. Error texts quote the input:
    # Go's time quotes non-ASCII and control bytes as \xNN, S-Go as QuoteToASCII, so the parsed
    # texts are printable ASCII (the two agree there); the µs spellings are parsed in valid texts.
    for _ in range(200):
        v = rng.choice([0, 1, -1, 999, 1000, 1500, 10**6, 10**9, 90 * 10**9, 2**63 - 1, -2**63 + 1,
                        rng.randint(-2**63 + 1, 2**63 - 1), rng.randint(-10**12, 10**12)])
        T.append((f"ln(Q(time.Duration({v}).String()) + I(int(time.Duration({v}).Milliseconds())))",
                  f"ln(Q(time.Duration({v}).String()) + I(time.Duration({v}).Milliseconds()))"))
    units = ["ns", "us", "µs", "μs", "ms", "s", "m", "h"]
    for _ in range(300):
        t = rng.choice(["", "-", "+"])
        for _ in range(rng.randint(1, 3)):
            t += str(rng.randint(0, 999)) + rng.choice(["", "", "." + str(rng.randint(0, 999))]) + rng.choice(units)
        both(f"d, err := time.ParseDuration({lit(t.encode())}); ln(Q(d.String()) + E(err))")
    alpha = "0123456789.+-hmsunx "
    for _ in range(300):
        t = "".join(rng.choice(alpha) for _ in range(rng.randint(0, 8)))
        both(f"d, err := time.ParseDuration({lit(t.encode())}); ln(Q(d.String()) + E(err))")
    for t in ["0", "", "5", ".", ".s", "1.s", ".5s", "9223372036854775807ns", "9223372036854775808ns",
              "2562047h47m16.854775807s", "2562047h47m16.854775808s", "-0", "+0", "1h-1m"]:
        both(f"d, err := time.ParseDuration({lit(t.encode())}); ln(Q(d.String()) + E(err))")
    # std/time UTC / RFC 3339 (SGO-STD-010 v2, D206): FormatRFC3339, FormatRFC3339Millis,
    # ParseRFC3339, ParseRFC3339Millis, UnixDate, DateUnix.
    epochs = [
        0, 1, -1, 86399, 86400, -86400, -86401,
        -62135596800, -62135596801, -62167219200, -62167219201,  # 0001-01-01, 0000-01-01, -0001-12-31
        -2208988800, -2203977600,  # 1900-01-01, 1900-02-28
        951782400, 951868800,      # 2000-02-29, 2000-03-01
        4107542400,                # 2100-03-01
        253402300799, 253402300800,  # 9999-12-31T23:59:59Z, 10000-01-01T00:00:00Z
    ] + [rng.randint(-62167219200, 253402300799) for _ in range(120)]
    for ep in epochs:
        T.append((
            f"t := time.Unix({ep}, 0).UTC(); ln(Q(t.Format(time.RFC3339)) + I(t.Year()) + I(int(t.Month())) + I(t.Day()) + I(t.Hour()) + I(t.Minute()) + I(t.Second()) + I(int(t.Weekday())))",
            f"y, mo, d, h, mi, s, wd := time.UnixDate({ep}); ln(Q(time.FormatRFC3339({ep})) + I(y) + I(mo) + I(d) + I(h) + I(mi) + I(s) + I(wd))",
        ))
        ms = ep * 1000 + rng.choice([-1, 0, 1, 42, 500, 999])
        T.append((
            f"ln(Q(time.UnixMilli({ms}).UTC().Format(\"2006-01-02T15:04:05.000Z07:00\")))",
            f"ln(Q(time.FormatRFC3339Millis({ms})))",
        ))
    for _ in range(80):
        y = rng.choice([-5, 0, 1, 1900, 1969, 1970, 2000, 2024, 2100, 9999, rng.randint(1900, 2200)])
        mo = rng.choice([-1, 0, 1, 2, 12, 13, 25, rng.randint(1, 12)])
        d = rng.choice([-2, 0, 1, 28, 29, 30, 31, 32, rng.randint(1, 31)])
        h = rng.choice([-1, 0, 12, 23, 24, 25])
        mi = rng.choice([-1, 0, 30, 59, 60])
        s = rng.choice([-1, 0, 30, 59, 60])
        T.append((
            f"ln(I(int(time.Date({y}, time.Month({mo}), {d}, {h}, {mi}, {s}, 0, time.UTC).Unix())))",
            f"ln(I(time.DateUnix({y}, {mo}, {d}, {h}, {mi}, {s})))",
        ))
    rfc_valid = [
        "1970-01-01T00:00:00Z", "1969-12-31T23:59:59Z", "1969-12-31T23:59:59.5Z",
        "1969-12-31T23:59:59.05Z", "1969-12-31T23:59:59.999999Z",
        "0000-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "9999-12-31T23:59:59.999Z",
        "2000-02-29T12:34:56Z", "2024-02-29T23:59:59.123456789+05:30",
        "2026-12-29T16:07:15-03:00", "2026-01-01T00:00:00+00:00",
        "2026-01-01T00:00:00-00:00", "2026-06-15T08:09:10.001+23:59",
        "2026-06-15T08:09:10.7-23:59", "2026-06-15T08:09:10.123456789012Z",
    ]
    rfc_invalid = [
        "", "2026-01-01", "2026-01-01T00:00:00", "2026-01-01 00:00:00Z",
        "2026-01-01t00:00:00Z", "2026-01-01T00:00:00z",
        "1900-02-29T00:00:00Z", "2026-02-29T00:00:00Z", "2100-02-29T00:00:00Z",
        "2026-00-01T00:00:00Z", "2026-13-01T00:00:00Z", "2026-04-31T00:00:00Z",
        "2026-01-00T00:00:00Z", "2026-01-01T24:00:00Z", "2026-01-01T00:60:00Z",
        "2026-01-01T00:00:60Z", "2026-01-01T00:00:00.Z",
        "2026-01-01T00:00:00+05", "2026-01-01T00:00:00Zextra",
        "-0001-01-01T00:00:00Z", "10000-01-01T00:00:00Z",
    ]
    for s in rfc_valid + rfc_invalid:
        q = lit(s.encode())
        T.append((
            f"t, err := time.Parse(time.RFC3339Nano, {q}); if err != nil {{ ln(\"err\") }} else {{ ln(I(int(t.Unix())) + I(int(t.UnixMilli()))) }}",
            f"s1, err1 := time.ParseRFC3339({q}); s2, err2 := time.ParseRFC3339Millis({q}); if err1 != nil || err2 != nil {{ if (err1 == nil) != (err2 == nil) {{ ln(\"mismatch\") }} else {{ ln(\"err\") }} }} else {{ ln(I(s1) + I(s2)) }}",
        ))
    return T


GO_PRELUDE = r'''package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"hash/crc32"
	"hash/fnv"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

var out strings.Builder

func ln(s string)        { out.WriteString(s); out.WriteByte('\n') }
func I(v int) string     { return strconv.Itoa(v) + ";" }
func U(v uint64) string  { return strconv.FormatUint(v, 10) + ";" }
func FV(b int64) float64 { return math.Float64frombits(uint64(b)) }
func B(v bool) string    { return strconv.FormatBool(v) + ";" }
func Q(s string) string  { return strconv.QuoteToASCII(s) + ";" }
func QL(a []string) string {
	if a == nil {
		return "nil;"
	}
	r := "["
	for _, s := range a {
		r += strconv.QuoteToASCII(s) + " "
	}
	return r + "];"
}
func QBL(a [][]byte) string {
	r := "["
	for _, s := range a {
		r += strconv.QuoteToASCII(string(s)) + strconv.Itoa(cap(s)) + " "
	}
	return r + "]" + strconv.Itoa(cap(a)) + ";"
}
func IL(a []int) string {
	r := "["
	for _, v := range a {
		r += strconv.Itoa(v) + " "
	}
	return r + "];"
}
func E(err error) string {
	if err == nil {
		return "nil;"
	}
	var ne *strconv.NumError
	if errors.As(err, &ne) {
		return "strconv." + ne.Func + ": parsing " + strconv.QuoteToASCII(ne.Num) + ": " + ne.Err.Error() + ";"
	}
	return err.Error() + ";"
}
func goUpper(s string) string {
	b := []byte(s)
	for i, c := range b {
		if 'a' <= c && c <= 'z' {
			b[i] = c - 32
		}
	}
	return string(b)
}
func goLower(s string) string {
	b := []byte(s)
	for i, c := range b {
		if 'A' <= c && c <= 'Z' {
			b[i] = c + 32
		}
	}
	return string(b)
}
func goEqualFold(s, t string) bool { return goLower(s) == goLower(t) }
func goPerm(n, k int) []int {
	p := make([]int, n)
	for i := range p {
		p[i] = i
	}
	sort.SliceStable(p, func(a, b int) bool { return p[a]%k < p[b]%k })
	return p
}

var _ = utf8.RuneError
var _ = bytes.Equal
'''

SGO_PRELUDE = r'''package main

import (
	"sgo"
	"std/bytes"
	"std/encoding/binary"
	"std/fmt"
	"std/hash/crc32"
	"std/hash/fnv"
	"std/math"
	"std/sort"
	"std/strconv"
	"std/strings"
	"std/time"
	"std/utf8"
)

type outBuf struct {
	b strings.Builder
}

func (o *outBuf) ln(s string) {
	_, _ = o.b.WriteString(s)
	_ = o.b.WriteByte('\n')
}
func I(v int) string    { return strconv.Itoa(v) + ";" }
func U(v uint64) string { return strconv.FormatUint(v, 10) + ";" }
func FV(b int) float64  { return math.Float64frombits(b) }
func B(v bool) string   { return strconv.FormatBool(v) + ";" }
func Q(s string) string { return strconv.QuoteToASCII(s) + ";" }
func QL(a []string) string {
	if a == nil {
		return "nil;"
	}
	r := "["
	for _, s := range a {
		r += strconv.QuoteToASCII(s) + " "
	}
	return r + "];"
}
func QBL(a [][]byte) string {
	r := "["
	for _, s := range a {
		r += strconv.QuoteToASCII(string(s)) + strconv.Itoa(cap(s)) + " "
	}
	return r + "]" + strconv.Itoa(cap(a)) + ";"
}
func IL(a []int) string {
	r := "["
	for _, v := range a {
		r += strconv.Itoa(v) + " "
	}
	return r + "];"
}
func E(err error) string {
	if err == nil {
		return "nil;"
	}
	return err.Error() + ";"
}
'''


def build_programs(T, chunk=150):
    go_funcs, sgo_funcs = [], []
    for k in range(0, len(T), chunk):
        part = T[k:k + chunk]
        go_funcs.append(f"func part{k}() {{\n" + "".join(f"\t{{\n\t\t{g}\n\t}}\n" for g, _ in part) + "}\n")
        body = "".join(f"\t{{\n\t\t{s.replace('ln(', 'o.ln(')}\n\t}}\n" for _, s in part)
        sgo_funcs.append(f"func part{k}(o *outBuf) {{\n{body}}}\n")
    go = GO_PRELUDE + "\n".join(go_funcs) + "\nfunc main() {\n" + "".join(f"\tpart{k}()\n" for k in range(0, len(T), chunk)) + "\tos.Stdout.WriteString(out.String())\n}\n"
    sgo = SGO_PRELUDE + "\n".join(sgo_funcs) + "\nfunc main(root *sgo.Context) error {\n\to := &outBuf{}\n" + "".join(f"\tpart{k}(o)\n" for k in range(0, len(T), chunk)) + "\treturn root.Stdout().WriteString(o.b.String())\n}\n"
    return go, sgo


def main():
    seed, nstr = 1, 120
    args = sys.argv[1:]
    while args:
        a = args.pop(0)
        if a == "--seed":
            seed = int(args.pop(0))
        elif a == "--strings":
            nstr = int(args.pop(0))
        else:
            sys.exit(__doc__)
    rng = random.Random(seed)
    strs = EDGE + random_strings(rng, nstr)
    T = snippets(rng, strs)
    go_src, sgo_src = build_programs(T)
    sgo, go = tool_paths()
    tmp = tempfile.mkdtemp(prefix="sgo-std-diff-")
    try:
        gdir, sdir = os.path.join(tmp, "go"), os.path.join(tmp, "sgo")
        os.makedirs(gdir)
        os.makedirs(sdir)
        open(os.path.join(gdir, "main.go"), "w").write(go_src)
        open(os.path.join(gdir, "go.mod"), "w").write("module stddiff\n\ngo 1.26\n")
        open(os.path.join(sdir, "main.sgo"), "w").write(sgo_src)
        open(os.path.join(sdir, "sgo.mod"), "w").write(f"module example.com/stddiff\n\nsgo {VERSION}\n")
        env = dict(os.environ, GOTOOLCHAIN="local", GOFLAGS="", GO111MODULE="on")
        g = subprocess.run([go, "run", "."], cwd=gdir, env=env, capture_output=True, text=True, timeout=600)
        if g.returncode != 0:
            sys.exit("test-std-diff: Go program failed:\n" + g.stderr[-3000:])
        b = subprocess.run([sgo, "build", "-o", "p", "."], cwd=sdir, capture_output=True, text=True, timeout=900)
        if b.returncode != 0:
            sys.exit("test-std-diff: S-Go build failed:\n" + b.stderr[-3000:])
        s = subprocess.run([os.path.join(sdir, "p")], cwd=sdir, capture_output=True, text=True, timeout=600)
        if s.returncode != 0:
            sys.exit("test-std-diff: S-Go program failed:\n" + s.stderr[-3000:])
        gl, sl = g.stdout.split("\n"), s.stdout.split("\n")
        bad = 0
        for i, (x, y) in enumerate(zip(gl, sl)):
            if x != y:
                bad += 1
                if bad <= 10:
                    print(f"test-std-diff: line {i}: {T[i][1]}\n  go:  {x}\n  sgo: {y}")
        if len(gl) != len(sl):
            bad += 1
            print(f"test-std-diff: {len(gl)} Go lines, {len(sl)} S-Go lines")
        if bad:
            sys.exit(f"test-std-diff: FAIL: {bad} differing line(s) of {len(T)} (seed {seed})")
        print(f"test-std-diff: ok: {len(T)} checks identical to Go's packages (seed {seed}, {len(strs)} strings)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
