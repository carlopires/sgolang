#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-http-live.py - std/net/http against Go net/http on loopback (SGO-STD-034).

1. The S-Go client (ClientConn, plain and through std/crypto/tls) against a Go net/http server
   with HTTP and HTTPS (a fresh test CA): keep-alive, a POST, a chunked response, HEAD, a large
   body, a status without a body, Connection: close and the refusal to reuse the connection.
2. Go net/http client against the S-Go server (Serve): keep-alive reuse, Content-Length,
   chunked and 100-continue uploads, HEAD, 404, refusals of hostile requests, and a shutdown
   requested through the channel the handler shares with main.

Each side prints a transcript that must equal the expected one.

    test-http-live.py
"""

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
HERE = os.path.join(ROOT, "sgo", "scripts", "std-http")
sys.path.insert(0, os.path.join(ROOT, "sgo", "scripts"))
import importlib.util
_spec = importlib.util.spec_from_file_location("stdhttp", os.path.join(ROOT, "sgo", "scripts", "test-std-http.py"))
_t = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_t)
SGO, GO, VERSION = _t.SGO, _t.GO, _t.VERSION

PLAIN, TLS, SERVE = 47991, 47992, 47993

WANT_CLIENT = open(os.path.join(HERE, "live_client.want")).read()
WANT_FETCH = "fetch https://localhost:%d/hello: 200 OK [hello]\nfetch https://127.0.0.1:%d/hello: error tls: failed to verify certificate: x509: cannot validate certificate for 127.0.0.1 because it doesn't contain any IP SANs\n" % (TLS, TLS)
WANT_SERVER = open(os.path.join(HERE, "live_server.want")).read()


def go_build(d, name, src):
    sd = os.path.join(d, name)
    os.makedirs(sd)
    open(os.path.join(sd, "main.go"), "w").write(open(os.path.join(HERE, src)).read())
    open(os.path.join(sd, "go.mod"), "w").write("module %s\n\ngo 1.26\n" % name)
    exe = os.path.join(d, name + ".exe")
    r = subprocess.run([GO, "build", "-o", exe, "."], cwd=sd, capture_output=True, text=True, timeout=600,
                       env=dict(os.environ, GOTOOLCHAIN="local"))
    if r.returncode:
        sys.exit("test-http-live: building %s failed:\n%s%s" % (name, r.stdout, r.stderr))
    return exe


def sgo_dir(d, name, src, subst, grants):
    m = os.path.join(d, name)
    os.makedirs(m)
    text = open(os.path.join(HERE, src)).read()
    for k, v in subst.items():
        text = text.replace(k, v)
    open(os.path.join(m, "main.sgo"), "w").write(text)
    open(os.path.join(m, "sgo.mod"), "w").write("module example.com/%s\n\nsgo %s\n%s" % (name, VERSION, grants))
    return m


FETCH_MAIN = """package main

import (
	"sgo"
	"std/crypto/x509"
	"std/encoding/hex"

	"example.com/https/fetch"
)

func main(root *sgo.Context) error {
	der := check hex.DecodeString("CADER")
	ca := check x509.ParseCertificate(der)
	pool := x509.NewCertPool()
	pool.AddCert(ca)
	out := ""
	for _, u := range []string{"https://localhost:TLSPORT/hello", "https://127.0.0.1:TLSPORT/hello"} {
		resp, err := fetch.Fetch(root, u, pool, NOW, 10000)
		if err != nil {
			out += "fetch " + u + ": error " + err.Error() + "\\n"
			continue
		}
		out += "fetch " + u + ": " + resp.Status + " [" + resp.Body + "]\\n"
	}
	return root.Stdout().WriteString(out)
}
"""


def fetch_example(d, ca, now):
    """Runs sgo/examples/https/fetch against the Go HTTPS server, trusting its test CA."""
    m = os.path.join(d, "fetchexample")
    shutil.copytree(os.path.join(ROOT, "sgo", "examples", "https", "fetch"), os.path.join(m, "fetch"))
    text = FETCH_MAIN.replace("CADER", ca).replace("TLSPORT", str(TLS)).replace("NOW", now)
    open(os.path.join(m, "main.sgo"), "w").write(text)
    open(os.path.join(m, "sgo.mod"), "w").write("module example.com/https\n\nsgo %s\ngrant connect localhost:%d\n"
                                                 "grant connect 127.0.0.1:%d\ngrant entropy\n" % (VERSION, TLS, TLS))
    r = subprocess.run([SGO, "run", "."], cwd=m, capture_output=True, text=True, timeout=600)
    return r.stdout + r.stderr


def check(label, got, want):
    if got.strip() == want.strip():
        print("test-http-live: %s ok (%d lines)" % (label, len(want.strip().splitlines())))
        return 0
    print("test-http-live: %s differs\n--- got\n%s\n--- want\n%s" % (label, got, want))
    return 1


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as d:
        # 1. S-Go client against the Go server.
        srv = subprocess.Popen([go_build(d, "goserver", "live_server.go.txt"), "-addr", "127.0.0.1:%d" % PLAIN,
                                "-tlsaddr", "127.0.0.1:%d" % TLS, "-cadir", d],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            if srv.stdout.readline().strip() != "ready":
                sys.exit("test-http-live: the Go server did not start")
            ca = open(os.path.join(d, "ca.der"), "rb").read().hex()
            now = open(os.path.join(d, "now")).read().strip()
            m = sgo_dir(d, "sgoclient", "live_client.sgo",
                        {"PLAINPORT": str(PLAIN), "TLSPORT": str(TLS), "CADER": ca, "NOW": now},
                        "grant connect 127.0.0.1:%d\ngrant connect 127.0.0.1:%d\ngrant entropy\n" % (PLAIN, TLS))
            r = subprocess.run([SGO, "run", "."], cwd=m, capture_output=True, text=True, timeout=600)
            bad += check("S-Go client against Go server", r.stdout + r.stderr, WANT_CLIENT)

            # 3. The https example: its package fetch against the Go HTTPS server.
            bad += check("examples/https fetch against Go server", fetch_example(d, ca, now), WANT_FETCH)
        finally:
            srv.kill()
            srv.wait()

        # 2. Go client against the S-Go server.
        cl = go_build(d, "goclient", "live_client.go.txt")
        m = sgo_dir(d, "sgoserver", "live_server.sgo", {"SERVEPORT": str(SERVE)},
                    "grant listen 127.0.0.1:%d\ngrant clock\n" % SERVE)
        r = subprocess.run([SGO, "build", "-o", os.path.join(d, "sgoserver.exe"), "."], cwd=m,
                           capture_output=True, text=True, timeout=600)
        if r.returncode:
            sys.exit("test-http-live: building the S-Go server failed:\n" + r.stdout + r.stderr)
        server = subprocess.Popen([os.path.join(d, "sgoserver.exe")], cwd=m, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)
        try:
            c = subprocess.run([cl, "127.0.0.1:%d" % SERVE], capture_output=True, text=True, timeout=120)
            sout, _ = server.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            server.kill()
            sout, _ = server.communicate()
        bad += check("Go client against S-Go server", c.stdout + c.stderr + sout, WANT_SERVER)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
