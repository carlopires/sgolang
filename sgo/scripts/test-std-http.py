#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-http.py - std/net/http messages against Go's net/http (D203, SGO-STD-034).

Writes each case (a request, or a response with the request method) to a file, reads every file
with an S-Go program over std/net/http and with a Go program over net/http, and requires identical
output line by line: the parsed fields, header and body, or the error text. The Go side applies
the checks Go's server adds after http.ReadRequest (protocol version, Host).

    test-std-http.py [-v]
"""

import json
import os
import platform
import subprocess
import sys
import tempfile

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
HERE = os.path.join(ROOT, "sgo", "scripts", "std-http")
VERSION = open(os.path.join(ROOT, "sgo", "spec", "VERSION")).read().strip()


def tool_paths():
    goos = {"Darwin": "darwin", "Linux": "linux"}[platform.system()]
    goarch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    sgo = os.path.join(ROOT, "pkg", "tool", f"{goos}_{goarch}", "sgo")
    cache = os.environ.get("SGO_CACHE", os.path.expanduser("~/.cache/sgolang"))
    pinned = json.load(open(os.path.join(ROOT, "sgo", "UPSTREAM.lock.json")))["bootstrap"]["pinned_version"]
    go = os.path.join(cache, "bootstrap", f"{pinned}-{goos}-{goarch}", "go", "bin", "go")
    return sgo, go


SGO, GO = tool_paths()


def load_cases():
    sys.path.insert(0, HERE)
    import cases
    return cases.CASES


def run(argv, cwd):
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=900)
    if r.returncode:
        sys.exit("test-std-http: %s failed:\n%s%s" % (argv[0], r.stdout[-2000:], r.stderr[-2000:]))
    return r.stdout.splitlines()


def run_both(cases):
    """Runs the S-Go and Go programs over cases; returns (sgo lines, go lines)."""
    with tempfile.TemporaryDirectory() as d:
        data = os.path.join(d, "cases")
        os.mkdir(data)
        for i, (kind, method, msg, *_) in enumerate(cases):
            name = "%04d.%s.%s" % (i, kind, method or "-")
            open(os.path.join(data, name), "wb").write(msg.encode("latin-1"))
        sd = os.path.join(d, "s")
        os.mkdir(sd)
        open(os.path.join(sd, "main.sgo"), "w").write(open(os.path.join(HERE, "main.sgo")).read())
        open(os.path.join(sd, "sgo.mod"), "w").write(
            f"module example.com/stdhttp\n\nsgo {VERSION}\n\ngrant dir cases {data} ro\n")
        gd = os.path.join(d, "g")
        os.mkdir(gd)
        open(os.path.join(gd, "main.go"), "w").write(open(os.path.join(HERE, "main.go.txt")).read())
        open(os.path.join(gd, "go.mod"), "w").write("module stdhttp\n\ngo 1.26\n")
        return run([SGO, "run", "."], sd), run([GO, "run", ".", data], gd)


def compare(label, cases, verbose):
    """Compares S-Go with Go over cases; returns (differences, S-Go's written messages)."""
    got, want = run_both(cases)
    bad = 0
    wires = []
    for i, (kind, method, msg, *_) in enumerate(cases):
        g = got[i] if i < len(got) else "<missing>"
        w = want[i] if i < len(want) else "<missing>"
        g, _, extra = g.partition("\t")
        if extra.startswith("wire "):
            wires.append((kind, method or "GET", bytes.fromhex(extra[5:]).decode("latin-1"), g))
        elif extra:
            bad += 1
            print("%s case %d: S-Go could not write what it read: %s" % (label, i, bytes.fromhex(extra[5:]).decode("latin-1")))
        if g != w:
            bad += 1
            print("%s case %d (%s %s) %r\n  sgo: %s\n  go:  %s" % (label, i, kind, method, msg[:160], g, w))
        elif verbose:
            print("%s case %d ok: %s" % (label, i, w))
    if len(got) != len(want):
        bad += 1
        print("%s: line counts differ: sgo %d, go %d" % (label, len(got), len(want)))
    return bad, wires


def main():
    verbose = "-v" in sys.argv[1:]
    cases = load_cases()
    bad, wires = compare("read", cases, verbose)
    # What S-Go writes must read the same in Go and in S-Go.
    bad2, _ = compare("write", wires, verbose)
    # And keep what was read: the status, method, target, host and body (the proto, Close and
    # the framing fields may be normalized by writing).
    got, _ = run_both(wires)
    for (kind, method, msg, first), again in zip(wires, got):
        a, b = first.split(" "), again.partition("\t")[0].split(" ")
        if a[0] != b[0] or [a[i] for i in (1, 2, 3, 4, 7)] != [b[i] for i in (1, 2, 3, 4, 7)]:
            bad2 += 1
            print("write: %r does not keep what was read\n  read:  %s\n  again: %s" % (msg[:160], first, again))
    print("test-std-http: %d cases read, %d written and read back; %d differ" %
          (len(cases), len(wires), bad + bad2))
    sys.exit(1 if bad + bad2 else 0)


if __name__ == "__main__":
    main()
