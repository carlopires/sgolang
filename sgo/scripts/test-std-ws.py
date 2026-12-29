#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-std-ws.py - W33 differential & live interop checks (SGO-STD-008, 034, 038, 039).

1. std/crypto/sha1 differential check against Go's crypto/sha1 on seeded inputs.
2. Live HTTP/1.1 streaming (SSE/chunked flush, ClientConn.DoStream, keep-alive after drain,
   deferred Expect: 100-continue, 101 Switching Protocols hijack preserving buffered bytes)
   between S-Go std/net/http and Go net/http.
3. Live RFC 6455 WebSocket interop between S-Go std/net/websocket and a Go stdlib RFC 6455 peer:
   - S-Go client (ws:// and wss:// over std/crypto/tls) against Go RFC 6455 server: text, UTF-8,
     binary, empty, 126-byte, 70 KiB (64-bit length), 3-fragment message with interleaved Ping,
     subprotocol negotiation, non-101 rejection, graceful Close, and hostile frames.
   - Go RFC 6455 client against S-Go ServeStream + websocket.Accept server: subprotocol, text,
     binary, 70 KiB masked frame, 3-fragment masked message with interleaved Ping, 400/426 bad
     upgrade rejections, graceful Close echo.
   - Go RFC 6455 client against S-Go concurrent 2-task full-duplex *sgo.Conn (NewReader +
     NewWriter in a nursery) server: concurrent unsolicited pushes + echo + Ping/Pong.

    test-std-ws.py [--seed N]
"""

import json
import os
import platform
import random
import subprocess
import sys
import tempfile

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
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
PLAIN_GO, TLS_GO, SGO_SRV, SGO_DUPLEX = 48101, 48102, 48103, 48104


def go_build(d, name, src):
    sd = os.path.join(d, name)
    os.makedirs(sd)
    open(os.path.join(sd, "main.go"), "w").write(src)
    open(os.path.join(sd, "go.mod"), "w").write(f"module {name}\n\ngo 1.26\n")
    exe = os.path.join(d, name + ".exe")
    r = subprocess.run([GO, "build", "-o", exe, "."], cwd=sd, capture_output=True, text=True, timeout=600,
                       env=dict(os.environ, GOTOOLCHAIN="local"))
    if r.returncode:
        sys.exit(f"test-std-ws: building Go {name} failed:\n{r.stdout}{r.stderr}")
    return exe


def sgo_build(d, name, src, grants):
    sd = os.path.join(d, name)
    os.makedirs(sd)
    open(os.path.join(sd, "main.sgo"), "w").write(src)
    open(os.path.join(sd, "sgo.mod"), "w").write(f"module example.com/{name}\n\nsgo {VERSION}\n{grants}")
    exe = os.path.join(d, name + ".exe")
    r = subprocess.run([SGO, "build", "-o", exe, "."], cwd=sd, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"test-std-ws: building S-Go {name} failed:\n{r.stdout}{r.stderr}")
    return exe, sd


def test_sha1_diff(seed):
    rnd = random.Random(seed)
    msgs = [bytes(rnd.randrange(256) for _ in range(n))
            for n in list(range(0, 130)) + [rnd.randrange(130, 2000) for _ in range(60)]]
    lit = ", ".join("{" + ", ".join(str(b) for b in m) + "}" for m in msgs)
    chunks = "1, 3, 63, 64, 65, 512"
    body = """
	for _, m := range msgs {
		a := sha1.Sum(m)
		out = append(out, hex.EncodeToString(a[:]))
		for _, c := range chunks {
			d := sha1.New()
			for i := 0; i < len(m); i = i + c {
				j := i + c
				if j > len(m) {
					j = len(m)
				}
				_, _ = d.Write(m[i:j])
			}
			s1 := d.Sum([]byte{})
			d.Reset()
			_, _ = d.Write(m)
			s2 := d.Sum([]byte{9})
			out = append(out, hex.EncodeToString(s1)+" "+hex.EncodeToString(s2))
		}
	}
"""
    gosrc = f"""package main
import ("crypto/sha1"; "encoding/hex"; "fmt"; "strings")
func main() {{
	out := []string{{}}
	msgs := [][]byte{{{lit}}}
	chunks := []int{{{chunks}}}
{body}
	fmt.Print(strings.Join(out, "\\n") + "\\n")
}}
"""
    sgosrc = f"""package main
import ("sgo"; "std/crypto/sha1"; "std/encoding/hex"; "std/strings")
func main(root *sgo.Context) error {{
	out := []string{{}}
	msgs := [][]byte{{{lit}}}
	chunks := []int{{{chunks}}}
{body}
	return root.Stdout().WriteString(strings.Join(out, "\\n") + "\\n")
}}
"""
    with tempfile.TemporaryDirectory() as d:
        gexe = go_build(d, "gosha1", gosrc)
        sexe, sd = sgo_build(d, "sgosha1", sgosrc, "")
        gr = subprocess.run([gexe], capture_output=True, text=True, timeout=120)
        sr = subprocess.run([sexe], cwd=sd, capture_output=True, text=True, timeout=120)
        if gr.returncode or sr.returncode:
            sys.exit(f"test-std-ws: sha1 run failed: go={gr.returncode} sgo={sr.returncode}\n{gr.stderr}{sr.stderr}")
        gl, sl = gr.stdout.splitlines(), sr.stdout.splitlines()
        bad = [i for i in range(max(len(gl), len(sl))) if i >= len(gl) or i >= len(sl) or gl[i] != sl[i]]
        print(f"test-std-ws: sha1: {len(gl)} checks (seed {seed}); {len(bad)} differ")
        if bad:
            i = bad[0]
            sys.exit(f"sha1 diff at {i}: go={gl[i]!r} sgo={sl[i]!r}")


GO_SERVER = r"""package main

import (
	"bufio"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha1"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/binary"
	"flag"
	"fmt"
	"io"
	"math/big"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const wsGUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

func acceptKey(k string) string {
	h := sha1.Sum([]byte(k + wsGUID))
	return base64.StdEncoding.EncodeToString(h[:])
}

func readClientFrame(r *bufio.Reader) (fin bool, op byte, payload []byte, err error) {
	hdr := make([]byte, 2)
	if _, err = io.ReadFull(r, hdr); err != nil {
		return
	}
	fin = (hdr[0] & 0x80) != 0
	op = hdr[0] & 0x0f
	if (hdr[1] & 0x80) == 0 {
		err = fmt.Errorf("client frame unmasked")
		return
	}
	plen := uint64(hdr[1] & 0x7f)
	if plen == 126 {
		var ext [2]byte
		if _, err = io.ReadFull(r, ext[:]); err != nil {
			return
		}
		plen = uint64(binary.BigEndian.Uint16(ext[:]))
	} else if plen == 127 {
		var ext [8]byte
		if _, err = io.ReadFull(r, ext[:]); err != nil {
			return
		}
		plen = binary.BigEndian.Uint64(ext[:])
	}
	var mask [4]byte
	if _, err = io.ReadFull(r, mask[:]); err != nil {
		return
	}
	payload = make([]byte, plen)
	if _, err = io.ReadFull(r, payload); err != nil {
		return
	}
	for i := range payload {
		payload[i] ^= mask[i&3]
	}
	return
}

func writeServerFrame(w io.Writer, fin bool, rsv byte, masked bool, op byte, payload []byte) error {
	b0 := op | rsv
	if fin {
		b0 |= 0x80
	}
	hdr := []byte{b0}
	var mb byte
	if masked {
		mb = 0x80
	}
	n := len(payload)
	if n < 126 {
		hdr = append(hdr, mb|byte(n))
	} else if n <= 65535 {
		hdr = append(hdr, mb|126, byte(n>>8), byte(n&0xff))
	} else {
		hdr = append(hdr, mb|127)
		var ext [8]byte
		binary.BigEndian.PutUint64(ext[:], uint64(n))
		hdr = append(hdr, ext[:]...)
	}
	if masked {
		hdr = append(hdr, 1, 2, 3, 4)
	}
	if _, err := w.Write(hdr); err != nil {
		return err
	}
	if masked {
		cp := make([]byte, len(payload))
		for i := range payload {
			cp[i] = payload[i] ^ byte((i&3)+1)
		}
		_, err := w.Write(cp)
		return err
	}
	_, err := w.Write(payload)
	return err
}

func hijackWS(w http.ResponseWriter, r *http.Request, proto string) (net.Conn, *bufio.ReadWriter, error) {
	hj, ok := w.(http.Hijacker)
	if !ok {
		return nil, nil, fmt.Errorf("no hijack")
	}
	c, rw, err := hj.Hijack()
	if err != nil {
		return nil, nil, err
	}
	acc := acceptKey(strings.TrimSpace(r.Header.Get("Sec-WebSocket-Key")))
	resp := "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + "\r\n"
	if proto != "" {
		resp += "Sec-WebSocket-Protocol: " + proto + "\r\n"
	}
	resp += "\r\n"
	if _, err := rw.WriteString(resp); err != nil {
		c.Close()
		return nil, nil, err
	}
	if err := rw.Flush(); err != nil {
		c.Close()
		return nil, nil, err
	}
	return c, rw, nil
}

func makeHandler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/sse", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		fl := w.(http.Flusher)
		for i := 1; i <= 3; i++ {
			fmt.Fprintf(w, "data: ev%d\n\n", i)
			fl.Flush()
		}
	})
	mux.HandleFunc("/fixed", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", "5")
		w.Write([]byte("fixed"))
	})
	mux.HandleFunc("/upgrade", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := w.(http.Hijacker).Hijack()
		if err != nil {
			return
		}
		defer c.Close()
		// Write 101 + immediate payload in a single write to verify client Hijack preserves read-ahead.
		rw.WriteString("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: raw\r\n\r\nWELCOME!")
		rw.Flush()
		buf := make([]byte, 3)
		if _, err := io.ReadFull(rw, buf); err == nil {
			rw.WriteString("ECHO:" + string(buf))
			rw.Flush()
		}
	})
	mux.HandleFunc("/deny", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusForbidden)
		w.Write([]byte("forbidden"))
	})
	mux.HandleFunc("/ws", func(w http.ResponseWriter, r *http.Request) {
		proto := ""
		if strings.Contains(r.Header.Get("Sec-WebSocket-Protocol"), "v1") {
			proto = "v1"
		}
		c, rw, err := hijackWS(w, r, proto)
		if err != nil {
			return
		}
		defer c.Close()
		for {
			_, op, payload, err := readClientFrame(rw.Reader)
			if err != nil {
				return
			}
			if op == 8 {
				writeServerFrame(rw, true, 0, false, 8, payload)
				rw.Flush()
				return
			}
			if op == 1 && string(payload) == "FRAG" {
				// Send 3 fragments with an interleaved Ping mid-fragment.
				writeServerFrame(rw, false, 0, false, 1, []byte("part1-"))
				writeServerFrame(rw, true, 0, false, 9, []byte("midping"))
				writeServerFrame(rw, false, 0, false, 0, []byte("part2-"))
				writeServerFrame(rw, true, 0, false, 0, []byte("part3\xf0\x9f\x98\x80"))
				rw.Flush()
				// Read expected Pong from client.
				_, pop, pdata, perr := readClientFrame(rw.Reader)
				if perr != nil || pop != 10 || string(pdata) != "midping" {
					return
				}
				continue
			}
			writeServerFrame(rw, true, 0, false, op, payload)
			rw.Flush()
		}
	})
	mux.HandleFunc("/bad-masked", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := hijackWS(w, r, "")
		if err != nil {
			return
		}
		defer c.Close()
		writeServerFrame(rw, true, 0, true, 1, []byte("bad"))
		rw.Flush()
	})
	mux.HandleFunc("/bad-rsv", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := hijackWS(w, r, "")
		if err != nil {
			return
		}
		defer c.Close()
		writeServerFrame(rw, true, 0x40, false, 1, []byte("rsv"))
		rw.Flush()
	})
	mux.HandleFunc("/bad-utf8", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := hijackWS(w, r, "")
		if err != nil {
			return
		}
		defer c.Close()
		writeServerFrame(rw, true, 0, false, 1, []byte{0xff, 0xfe})
		rw.Flush()
	})
	mux.HandleFunc("/bad-close", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := hijackWS(w, r, "")
		if err != nil {
			return
		}
		defer c.Close()
		writeServerFrame(rw, true, 0, false, 8, []byte{0x03, 0xed}) // 1005 forbidden on wire
		rw.Flush()
	})
	mux.HandleFunc("/bad-big", func(w http.ResponseWriter, r *http.Request) {
		c, rw, err := hijackWS(w, r, "")
		if err != nil {
			return
		}
		defer c.Close()
		writeServerFrame(rw, true, 0, false, 2, make([]byte, 200))
		rw.Flush()
	})
	return mux
}

func makeTLS(cadir string) *tls.Config {
	now := time.Now().UTC().Truncate(time.Second)
	caKey, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	caTmpl := &x509.Certificate{
		SerialNumber: big.NewInt(1),
		Subject:      pkix.Name{CommonName: "ws-test-ca"},
		NotBefore:    now.Add(-time.Hour), NotAfter: now.Add(24 * time.Hour),
		KeyUsage: x509.KeyUsageCertSign | x509.KeyUsageCRLSign, BasicConstraintsValid: true, IsCA: true,
	}
	caDER, _ := x509.CreateCertificate(rand.Reader, caTmpl, caTmpl, &caKey.PublicKey, caKey)
	os.WriteFile(filepath.Join(cadir, "ca.der"), caDER, 0600)
	os.WriteFile(filepath.Join(cadir, "now"), []byte(fmt.Sprintf("%d", now.Unix())), 0600)

	srvKey, _ := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	srvTmpl := &x509.Certificate{
		SerialNumber: big.NewInt(2),
		Subject:      pkix.Name{CommonName: "localhost"},
		DNSNames:     []string{"localhost"},
		NotBefore:    now.Add(-time.Hour), NotAfter: now.Add(24 * time.Hour),
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
	}
	caCert, _ := x509.ParseCertificate(caDER)
	srvDER, _ := x509.CreateCertificate(rand.Reader, srvTmpl, caCert, &srvKey.PublicKey, caKey)
	return &tls.Config{
		MinVersion: tls.VersionTLS13,
		Certificates: []tls.Certificate{{
			Certificate: [][]byte{srvDER, caDER},
			PrivateKey:  srvKey,
		}},
	}
}

func main() {
	addr := flag.String("addr", "", "")
	tlsaddr := flag.String("tlsaddr", "", "")
	cadir := flag.String("cadir", "", "")
	flag.Parse()

	h := makeHandler()
	ln1, err := net.Listen("tcp", *addr)
	if err != nil {
		panic(err)
	}
	ln2, err := tls.Listen("tcp", *tlsaddr, makeTLS(*cadir))
	if err != nil {
		panic(err)
	}
	go http.Serve(ln1, h)
	go http.Serve(ln2, h)
	fmt.Println("ready")
	select {}
}
"""

SGO_CLIENT = r"""package main

import (
	"sgo"
	"std/crypto/tls"
	"std/crypto/x509"
	"std/encoding/hex"
	"std/fmt"
	"std/io"
	"std/net/http"
	"std/net/websocket"
	"std/strings"
)

func testWS(c io.ReadWriter, ent *sgo.Entropy, host string, label string) error {
	cfg := websocket.DefaultConfig()
	cfg.Subprotocols = []string{"chat", "v1"}
	ws, resp := check websocket.Handshake(c, ent, host, "/ws", nil, cfg, http.DefaultLimits())
	if resp.StatusCode != 101 || ws.Subprotocol() != "v1" {
		return sgo.NewError(label + ": bad handshake")
	}
	// Empty, text UTF-8, binary, 126-byte (16-bit), 70 KiB (64-bit).
	check ws.WriteText("")
	m0 := check ws.ReadMessage()
	if m0.Type != websocket.TextMessage || m0.Data != "" {
		return sgo.NewError(label + ": empty mismatch")
	}
	check ws.WriteText("hello\U0001F600")
	m1 := check ws.ReadMessage()
	if m1.Type != websocket.TextMessage || m1.Data != "hello\U0001F600" {
		return sgo.NewError(label + ": utf8 mismatch")
	}
	bin := make([]byte, 256)
	for i := 0; i < 256; i++ {
		bin[i] = byte(i)
	}
	check ws.WriteBinary(string(bin))
	m2 := check ws.ReadMessage()
	if m2.Type != websocket.BinaryMessage || m2.Data != string(bin) {
		return sgo.NewError(label + ": binary mismatch")
	}
	s126 := strings.Repeat("x", 126)
	check ws.WriteText(s126)
	m3 := check ws.ReadMessage()
	if m3.Data != s126 {
		return sgo.NewError(label + ": 126-byte mismatch")
	}
	big := strings.Repeat("ABCD", 17500) // 70,000 bytes (64-bit extended length)
	check ws.WriteBinary(big)
	m4 := check ws.ReadMessage()
	if m4.Type != websocket.BinaryMessage || len(m4.Data) != 70000 || m4.Data != big {
		return sgo.NewError(label + ": 70k mismatch")
	}
	// Fragmented server response with interleaved Ping mid-fragment.
	check ws.WriteText("FRAG")
	m5 := check ws.ReadMessage()
	if m5.Type != websocket.TextMessage || m5.Data != "part1-part2-part3\U0001F600" {
		return sgo.NewError(label + ": frag mismatch: " + m5.Data)
	}
	// Graceful close handshake.
	check ws.Close(websocket.CloseNormalClosure, "bye")
	_, cerr := ws.ReadMessage()
	ce, ok := cerr.(websocket.CloseError)
	if !ok || ce.Code != websocket.CloseNormalClosure || ce.Text != "bye" {
		return sgo.NewError(label + ": close mismatch")
	}
	return nil
}

func main(root *sgo.Context) error {
	ent := root.Entropy()

	// 1. HTTP DoStream + keep-alive reuse after drain + Hijack.
	nursery (n) {
		c := check n.Dial("127.0.0.1:PLAINPORT")
		cc := http.NewClientConn(c, http.DefaultLimits())
		r1 := check cc.DoStream(root, &http.Request{Method: "GET", Target: "/sse", Proto: "HTTP/1.1", Host: "127.0.0.1:PLAINPORT", Header: http.Header{}, Body: "", Close: false})
		sseBody := check r1.Body.ReadAll()
		r2 := check cc.DoStream(root, &http.Request{Method: "GET", Target: "/fixed", Proto: "HTTP/1.1", Host: "127.0.0.1:PLAINPORT", Header: http.Header{}, Body: "", Close: false})
		fixBody := check r2.Body.ReadAll()
		r3 := check cc.DoStream(root, &http.Request{
			Method: "GET", Target: "/upgrade", Proto: "HTTP/1.1", Host: "127.0.0.1:PLAINPORT",
			Header: http.Header{"Connection": []string{"Upgrade"}, "Upgrade": []string{"raw"}}, Body: "", Close: false,
		})
		hj := check cc.Hijack()
		welcome := check hj.Read(16)
		check io.WriteString(hj, "ACK")
		echo := check hj.Read(16)
		check fmt.Fprintf(root.Stdout(), "http-stream: sse=%d fix=%s up=%d %s %s\n", []any{len(sseBody), fixBody, r3.StatusCode, welcome, echo})
	}

	// 2. WebSocket ws:// full suite.
	nursery (n) {
		c := check n.Dial("127.0.0.1:PLAINPORT")
		check testWS(c, ent, "127.0.0.1:PLAINPORT", "ws")
		check fmt.Fprintf(root.Stdout(), "ws-plain: ok\n", []any{})
	}

	// 3. WebSocket wss:// over std/crypto/tls.
	nursery (n) {
		caDER := check hex.DecodeString("CADER")
		ca := check x509.ParseCertificate(caDER)
		pool := x509.NewCertPool()
		pool.AddCert(ca)
		raw := check n.Dial("127.0.0.1:TLSPORT")
		tc := check tls.Client(raw, ent, tls.Config{ServerName: "localhost", RootCAs: pool, Time: NOW, NextProtos: []string{"http/1.1"}, CipherSuites: nil})
		check testWS(tc, ent, "localhost:TLSPORT", "wss")
		check fmt.Fprintf(root.Stdout(), "ws-tls: ok\n", []any{})
	}

	// 4. Non-101 rejection returns *http.Response.
	nursery (n) {
		c := check n.Dial("127.0.0.1:PLAINPORT")
		_, resp, herr := websocket.Handshake(c, ent, "127.0.0.1:PLAINPORT", "/deny", nil, websocket.DefaultConfig(), http.DefaultLimits())
		if herr == nil || resp == nil || resp.StatusCode != 403 || resp.Body != "forbidden" {
			return sgo.NewError("deny handshake mismatch")
		}
		check fmt.Fprintf(root.Stdout(), "ws-deny: 403 ok\n", []any{})
	}

	// 5. Hostile server frames rejected.
	for _, path := range []string{"/bad-masked", "/bad-rsv", "/bad-utf8", "/bad-close", "/bad-big"} {
		nursery (n) {
			c := check n.Dial("127.0.0.1:PLAINPORT")
			cfg := websocket.DefaultConfig()
			cfg.MaxMessageBytes = 64
			ws, _ := check websocket.Handshake(c, ent, "127.0.0.1:PLAINPORT", path, nil, cfg, http.DefaultLimits())
			if _, rerr := ws.ReadMessage(); rerr == nil {
				return sgo.NewError("hostile frame accepted: " + path)
			}
		}
	}
	check fmt.Fprintf(root.Stdout(), "ws-hostile: 5/5 rejected\n", []any{})
	return nil
}
"""

SGO_SERVER = r"""package main

import (
	"sgo"
	"std/bufio"
	"std/fmt"
	"std/io"
	"std/net/http"
	"std/net/websocket"
	"std/strings"
)

type streamSrv struct {
	stop chan bool
}

func (s streamSrv) ServeHTTPStream(task *sgo.Context, w *http.ResponseWriter, req *http.StreamRequest) error {
	switch req.Target {
	case "/sse":
		w.Header().Set("Content-Type", "text/event-stream")
		check w.WriteHeader(http.StatusOK)
		check io.WriteString(w, "c1|")
		check io.WriteString(w, "c2|")
		check io.WriteString(w, "c3")
		return nil
	case "/upload":
		sb := strings.Builder{}
		for {
			chunk, err := req.Body.Read(7)
			if err != nil {
				if io.IsEOF(err) {
					break
				}
				return err
			}
			_, _ = sb.WriteString(chunk)
		}
		check io.WriteString(w, "UP:"+sb.String())
		return nil
	case "/upgrade":
		w.Header().Set("Connection", "Upgrade")
		w.Header().Set("Upgrade", "raw")
		check w.WriteHeader(http.StatusSwitchingProtocols)
		rw := check w.Hijack()
		early := check rw.Read(16)
		check io.WriteString(rw, "HIJACKED:"+early)
		return nil
	case "/ws":
		cfg := websocket.DefaultConfig()
		cfg.Subprotocols = []string{"v1", "v2"}
		ws := check websocket.Accept(w, req, cfg)
		for {
			msg, err := ws.ReadMessage()
			if err != nil {
				return nil
			}
			check ws.WriteMessage(msg.Type, ws.Subprotocol()+":"+msg.Data)
		}
	case "/stop":
		check io.WriteString(w, "stopping")
		s.stop <- true
		return nil
	}
	check w.WriteHeader(http.StatusNotFound)
	check io.WriteString(w, "not found")
	return nil
}

func serveDuplexConn(c *sgo.Conn) error {
	br := bufio.NewReader(c)
	req := check http.ReadRequestHead(br, http.DefaultLimits())
	acc := check websocket.ValidateUpgradeRequest(req.Method, req.Header)
	check io.WriteString(c, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "+acc+"\r\n\r\n")
	leftover := check br.ReadN(br.Buffered())

	outCh := make(chan websocket.Message, 16)
	pushDone := make(chan bool, 1)
	nursery (n) {
		n.Spawn(func(t *sgo.Context) error {
			w := websocket.NewServerWriter(c)
			for msg := range outCh {
				if msg.Type == websocket.CloseMessage {
					_ = w.WriteClose(websocket.CloseNormalClosure, msg.Data)
					return nil
				}
				check w.WriteMessage(msg.Type, msg.Data)
			}
			return nil
		})
		n.Spawn(func(t *sgo.Context) error {
			outCh <- websocket.Message{Type: websocket.TextMessage, Data: "push-1"}
			outCh <- websocket.Message{Type: websocket.TextMessage, Data: "push-2"}
			pushDone <- true
			return nil
		})
		r := websocket.NewReader(c, leftover, false, websocket.DefaultConfig())
		for {
			msg, err := r.ReadMessage()
			if err != nil {
				<-pushDone
				if ce, ok := err.(websocket.CloseError); ok {
					outCh <- websocket.Message{Type: websocket.CloseMessage, Data: ce.Text}
				}
				close(outCh)
				return nil
			}
			if msg.Type == websocket.PingMessage {
				outCh <- websocket.Message{Type: websocket.PongMessage, Data: msg.Data}
				continue
			}
			outCh <- websocket.Message{Type: msg.Type, Data: "duplex:" + msg.Data}
		}
	}
}

func main(root *sgo.Context) error {
	stop := make(chan bool, 1)
	nursery (n) {
		ln1 := check n.Listen("127.0.0.1:SERVEPORT")
		ln2 := check n.Listen("127.0.0.1:DUPLEXPORT")
		lim := http.Limits{HeaderBytes: 1 << 20, BodyBytes: 10 << 20, ReadTimeoutMs: 30000, HandlerTimeoutMs: 0, TimeoutMs: 30000}
		n.Spawn(func(t *sgo.Context) error {
			_ = http.ServeStream(t, ln1, streamSrv{stop: stop}, lim)
			return nil
		})
		n.Spawn(func(t *sgo.Context) error {
			nursery (m) {
				for {
					c, err := ln2.Accept(m)
					if err != nil {
						return nil
					}
					m.Spawn(func(w *sgo.Context) error {
						_ = serveDuplexConn(c)
						_ = c.Close()
						return nil
					})
				}
			}
		})
		check fmt.Fprintf(root.Stdout(), "ready\n", []any{})
		<-stop
		check root.Sleep(100)
		n.Cancel()
	}
	return nil
}
"""

GO_CLIENT = r"""package main

import (
	"bufio"
	"crypto/rand"
	"crypto/sha1"
	"encoding/base64"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"sort"
	"strings"
)

const wsGUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

func acceptKey(k string) string {
	h := sha1.Sum([]byte(k + wsGUID))
	return base64.StdEncoding.EncodeToString(h[:])
}

func writeClientFrame(w io.Writer, fin bool, op byte, payload []byte) error {
	b0 := op
	if fin {
		b0 |= 0x80
	}
	hdr := []byte{b0}
	n := len(payload)
	if n < 126 {
		hdr = append(hdr, 0x80|byte(n))
	} else if n <= 65535 {
		hdr = append(hdr, 0x80|126, byte(n>>8), byte(n&0xff))
	} else {
		hdr = append(hdr, 0x80|127)
		var ext [8]byte
		binary.BigEndian.PutUint64(ext[:], uint64(n))
		hdr = append(hdr, ext[:]...)
	}
	var mask [4]byte
	rand.Read(mask[:])
	hdr = append(hdr, mask[:]...)
	if _, err := w.Write(hdr); err != nil {
		return err
	}
	masked := make([]byte, n)
	for i := range payload {
		masked[i] = payload[i] ^ mask[i&3]
	}
	_, err := w.Write(masked)
	return err
}

func readServerFrame(r *bufio.Reader) (op byte, payload []byte, err error) {
	hdr := make([]byte, 2)
	if _, err = io.ReadFull(r, hdr); err != nil {
		return
	}
	if (hdr[1] & 0x80) != 0 {
		err = fmt.Errorf("server sent masked frame")
		return
	}
	op = hdr[0] & 0x0f
	plen := uint64(hdr[1] & 0x7f)
	if plen == 126 {
		var ext [2]byte
		if _, err = io.ReadFull(r, ext[:]); err != nil {
			return
		}
		plen = uint64(binary.BigEndian.Uint16(ext[:]))
	} else if plen == 127 {
		var ext [8]byte
		if _, err = io.ReadFull(r, ext[:]); err != nil {
			return
		}
		plen = binary.BigEndian.Uint64(ext[:])
	}
	payload = make([]byte, plen)
	_, err = io.ReadFull(r, payload)
	return
}

func dialWS(addr, path, subprotos string) (net.Conn, *bufio.Reader, *http.Response) {
	c, err := net.Dial("tcp", addr)
	if err != nil {
		panic(err)
	}
	var raw [16]byte
	rand.Read(raw[:])
	key := base64.StdEncoding.EncodeToString(raw[:])
	req := "GET " + path + " HTTP/1.1\r\nHost: " + addr + "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key + "\r\nSec-WebSocket-Version: 13\r\n"
	if subprotos != "" {
		req += "Sec-WebSocket-Protocol: " + subprotos + "\r\n"
	}
	req += "\r\n"
	if _, err := c.Write([]byte(req)); err != nil {
		panic(err)
	}
	br := bufio.NewReader(c)
	resp, err := http.ReadResponse(br, &http.Request{Method: "GET"})
	if err != nil {
		panic(err)
	}
	if resp.StatusCode == 101 && resp.Header.Get("Sec-WebSocket-Accept") != acceptKey(key) {
		panic("bad Sec-WebSocket-Accept")
	}
	return c, br, resp
}

func main() {
	serveAddr := os.Args[1]
	duplexAddr := os.Args[2]

	// 1. Go http.Client against S-Go ServeStream: SSE chunked, chunked upload, 100-continue upload.
	cl := &http.Client{}
	r1, err := cl.Get("http://" + serveAddr + "/sse")
	if err != nil {
		panic(err)
	}
	b1, _ := io.ReadAll(r1.Body)
	r1.Body.Close()

	pr, pw := io.Pipe()
	go func() {
		pw.Write([]byte("hello-chunked-stream"))
		pw.Close()
	}()
	req2, _ := http.NewRequest("POST", "http://"+serveAddr+"/upload", pr)
	r2, err := cl.Do(req2)
	if err != nil {
		panic(err)
	}
	b2, _ := io.ReadAll(r2.Body)
	r2.Body.Close()

	// Expect: 100-continue upload.
	req3, _ := http.NewRequest("POST", "http://"+serveAddr+"/upload", strings.NewReader("expect-body"))
	req3.Header.Set("Expect", "100-continue")
	r3, err := cl.Do(req3)
	if err != nil {
		panic(err)
	}
	b3, _ := io.ReadAll(r3.Body)
	r3.Body.Close()

	// 2. Raw TCP 101 upgrade with early payload in the same write.
	rc, err := net.Dial("tcp", serveAddr)
	if err != nil {
		panic(err)
	}
	rc.Write([]byte("GET /upgrade HTTP/1.1\r\nHost: " + serveAddr + "\r\nConnection: Upgrade\r\nUpgrade: raw\r\n\r\nEARLY"))
	rbr := bufio.NewReader(rc)
	r4, err := http.ReadResponse(rbr, &http.Request{Method: "GET"})
	if err != nil || r4.StatusCode != 101 {
		panic("bad 101")
	}
	tail, _ := io.ReadAll(rbr)
	rc.Close()
	fmt.Printf("srv-stream: sse=%s up1=%s up2=%s hj=%s\n", string(b1), string(b2), string(b3), string(tail))

	// 3. Go RFC 6455 client against S-Go ServeStream + websocket.Accept.
	c, br, resp := dialWS(serveAddr, "/ws", "v2, v1")
	if resp.StatusCode != 101 || resp.Header.Get("Sec-WebSocket-Protocol") != "v1" {
		panic("bad ws accept")
	}
	writeClientFrame(c, true, 1, []byte("hello\xf0\x9f\x98\x80"))
	op1, d1, err := readServerFrame(br)
	if err != nil || op1 != 1 || string(d1) != "v1:hello\xf0\x9f\x98\x80" {
		panic("bad text echo")
	}
	big := []byte(strings.Repeat("Z", 70000))
	writeClientFrame(c, true, 2, big)
	op2, d2, err := readServerFrame(br)
	if err != nil || op2 != 2 || string(d2) != "v1:"+string(big) {
		panic("bad 70k echo")
	}
	// 3-fragment masked text with interleaved Ping.
	writeClientFrame(c, false, 1, []byte("aa-"))
	writeClientFrame(c, true, 9, []byte("ping1"))
	writeClientFrame(c, false, 0, []byte("bb-"))
	writeClientFrame(c, true, 0, []byte("cc"))
	pop, pd, err := readServerFrame(br)
	if err != nil || pop != 10 || string(pd) != "ping1" {
		panic("missing pong")
	}
	op3, d3, err := readServerFrame(br)
	if err != nil || op3 != 1 || string(d3) != "v1:aa-bb-cc" {
		panic("bad frag echo")
	}
	// Close echo.
	writeClientFrame(c, true, 8, []byte{0x03, 0xe8, 'o', 'k'})
	cop, cd, err := readServerFrame(br)
	if err != nil || cop != 8 || len(cd) < 2 || binary.BigEndian.Uint16(cd[:2]) != 1000 {
		panic("bad close echo")
	}
	c.Close()

	// Bad upgrade version -> 426 with Sec-WebSocket-Version: 13; missing key -> 400.
	bad1, _ := http.NewRequest("GET", "http://"+serveAddr+"/ws", nil)
	bad1.Header.Set("Connection", "Upgrade")
	bad1.Header.Set("Upgrade", "websocket")
	bad1.Header.Set("Sec-WebSocket-Version", "8")
	bad1.Header.Set("Sec-WebSocket-Key", "dGhlIHNhbXBsZSBub25jZQ==")
	br1, err := cl.Do(bad1)
	if err != nil || br1.StatusCode != 426 || br1.Header.Get("Sec-WebSocket-Version") != "13" {
		panic("expected 426")
	}
	br1.Body.Close()
	br2, err := cl.Get("http://" + serveAddr + "/ws")
	if err != nil || br2.StatusCode != 400 {
		panic("expected 400")
	}
	br2.Body.Close()
	fmt.Println("srv-ws: ok (subproto, 70k, frag+ping, close, 426, 400)")

	// 4. Go RFC 6455 client against S-Go 2-task full-duplex *sgo.Conn (NewReader + NewWriter).
	dc, dbr, dresp := dialWS(duplexAddr, "/duplex", "")
	if dresp.StatusCode != 101 {
		panic("bad duplex 101")
	}
	writeClientFrame(dc, true, 1, []byte("c1"))
	writeClientFrame(dc, true, 9, []byte("dp"))
	writeClientFrame(dc, true, 1, []byte("c2"))
	got := []string{}
	gotPong := false
	for len(got) < 4 || !gotPong {
		op, d, err := readServerFrame(dbr)
		if err != nil {
			panic(err)
		}
		if op == 10 && string(d) == "dp" {
			gotPong = true
		} else if op == 1 {
			got = append(got, string(d))
		}
	}
	writeClientFrame(dc, true, 8, []byte{0x03, 0xe8})
	readServerFrame(dbr)
	dc.Close()
	sort.Strings(got)
	fmt.Println("srv-duplex:", strings.Join(got, ","))

	// Cleanly stop S-Go server.
	rs, err := cl.Get("http://" + serveAddr + "/stop")
	if err != nil {
		panic(err)
	}
	rs.Body.Close()
}
"""

WANT_SGO_CLIENT = """http-stream: sse=33 fix=fixed up=101 WELCOME! ECHO:ACK
ws-plain: ok
ws-tls: ok
ws-deny: 403 ok
ws-hostile: 5/5 rejected
"""

WANT_GO_CLIENT = """srv-stream: sse=c1|c2|c3 up1=UP:hello-chunked-stream up2=UP:expect-body hj=HIJACKED:EARLY
srv-ws: ok (subproto, 70k, frag+ping, close, 426, 400)
srv-duplex: duplex:c1,duplex:c2,push-1,push-2
"""


def check_eq(label, got, want):
    if got.strip() == want.strip():
        print(f"test-std-ws: {label}: ok ({len(want.strip().splitlines())} lines)")
        return 0
    print(f"test-std-ws: {label}: DIFFERS\n--- got\n{got}\n--- want\n{want}")
    return 1


def main():
    seed = 1
    if "--seed" in sys.argv:
        seed = int(sys.argv[sys.argv.index("--seed") + 1])
    test_sha1_diff(seed)
    bad = 0
    with tempfile.TemporaryDirectory() as d:
        # Part 2 & 3a: S-Go client against Go server (plain HTTP/WS + TLS WSS).
        srv_exe = go_build(d, "gosrv", GO_SERVER)
        srv = subprocess.Popen(
            [srv_exe, "-addr", f"127.0.0.1:{PLAIN_GO}", "-tlsaddr", f"127.0.0.1:{TLS_GO}", "-cadir", d],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        try:
            if srv.stdout.readline().strip() != "ready":
                sys.exit("test-std-ws: Go server did not start")
            ca = open(os.path.join(d, "ca.der"), "rb").read().hex()
            now = open(os.path.join(d, "now")).read().strip()
            src = (SGO_CLIENT
                   .replace("PLAINPORT", str(PLAIN_GO))
                   .replace("TLSPORT", str(TLS_GO))
                   .replace("CADER", ca)
                   .replace("NOW", now))
            grants = (f"grant connect 127.0.0.1:{PLAIN_GO}\n"
                      f"grant connect 127.0.0.1:{TLS_GO}\n"
                      f"grant entropy\n")
            cli_exe, cli_dir = sgo_build(d, "sgocli", src, grants)
            r = subprocess.run([cli_exe], cwd=cli_dir, capture_output=True, text=True, timeout=120)
            bad += check_eq("S-Go client vs Go server (HTTP stream + ws + wss + hostile)",
                            r.stdout + r.stderr, WANT_SGO_CLIENT)
        finally:
            srv.kill()
            srv.wait()

        # Part 2 & 3b: Go client against S-Go ServeStream + websocket.Accept + 2-task duplex server.
        go_cli = go_build(d, "gocli", GO_CLIENT)
        srv_src = SGO_SERVER.replace("SERVEPORT", str(SGO_SRV)).replace("DUPLEXPORT", str(SGO_DUPLEX))
        srv_grants = f"grant listen 127.0.0.1:{SGO_SRV}\ngrant listen 127.0.0.1:{SGO_DUPLEX}\ngrant clock\n"
        sgo_srv_exe, sgo_srv_dir = sgo_build(d, "sgosrv", srv_src, srv_grants)
        sgo_srv = subprocess.Popen([sgo_srv_exe], cwd=sgo_srv_dir, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True)
        try:
            if sgo_srv.stdout.readline().strip() != "ready":
                sys.exit("test-std-ws: S-Go server did not start")
            c = subprocess.run([go_cli, f"127.0.0.1:{SGO_SRV}", f"127.0.0.1:{SGO_DUPLEX}"],
                               capture_output=True, text=True, timeout=30)
            if c.returncode != 0:
                sgo_srv.kill()
                sout, _ = sgo_srv.communicate()
                bad += 1
                print(f"test-std-ws: Go client failed (rc={c.returncode}):\n{c.stdout}{c.stderr}\n--- srv\n{sout}")
            else:
                sout, _ = sgo_srv.communicate(timeout=15)
                bad += check_eq("Go client vs S-Go server (ServeStream + WS Accept + 2-task duplex)",
                                c.stdout + c.stderr + sout, WANT_GO_CLIENT)
        except subprocess.TimeoutExpired as te:
            sgo_srv.kill()
            sout, _ = sgo_srv.communicate()
            bad += 1
            print(f"test-std-ws: Go client vs S-Go server timed out ({te.cmd})\n--- partial out\n{te.stdout or ''}\n--- partial err\n{te.stderr or ''}\n--- srv out\n{sout}")

    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
