#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-quic-h3.py — live UDP tests for std/net/quic (SGO-STD-040) and std/net/http3 (SGO-STD-041).

Verifies on real OS UDP sockets (loopback IPv4 and IPv6):
  1. QUIC v1 multi-cipher (AES-128-GCM, ChaCha20-Poly1305, AES-256-GCM), dynamic SNI CertSelector
     (ECDSA P-256, ECDSA P-384, Ed25519), 300 KiB multi-packet flow-controlled stream transfer
     (crossing MAX_STREAM_DATA / MAX_DATA windows), 8 concurrent streams, uni-streams, and RFC 9221
     DATAGRAM frames over both IPv4 and IPv6.
  2. QUIC v1 RFC 9002 PTO & packet-loss recovery through a deterministic lossy UDP forwarder
     (dropping handshake and application packets mid-flight) verifying bit-for-bit 64 KiB stream
     integrity.
  3. Live UDP HTTP/3 (RFC 9114/9204/9220/9297): concurrent GET, streaming POST with request &
     response trailers, streaming multi-chunk SSE-style response, Extended CONNECT (:protocol:
     webtransport) raw stream tunnel, and HTTP/3 QUIC datagrams.
"""
import os
import platform
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

ROOT = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()


def find_sgo():
    goos = "darwin" if sys.platform == "darwin" else "linux"
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    p = os.path.join(ROOT, "pkg", "tool", f"{goos}_{arch}", "sgo")
    if not os.path.exists(p):
        sys.exit(f"test-quic-h3: {p} not found; run sgo/scripts/build-stage0.sh")
    return p


def spec_version():
    return open(os.path.join(ROOT, "sgo", "spec", "VERSION")).read().strip()


def build_sgo(sgo, workdir, name, mod_text, src_text):
    d = os.path.join(workdir, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "sgo.mod"), "w") as f:
        f.write(mod_text)
    with open(os.path.join(d, "main.sgo"), "w") as f:
        f.write(src_text)
    bin_path = os.path.join(d, name)
    r = subprocess.run([sgo, "build", "-o", bin_path, "."], cwd=d, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"test-quic-h3: build {name} failed:\n{r.stdout}\n{r.stderr}")
    return bin_path


QUIC_SERVER = r'''package main

import (
	"sgo"
	"std/crypto/sha256"
	"std/crypto/tls"
	"std/crypto/x509"
	"std/encoding/hex"
	"std/encoding/pem"
	"std/errors"
	"std/io"
	"std/net/quic"
	"std/strconv"
)

type multiCertSelector struct {
	c256 tls.Certificate
	c384 tls.Certificate
	ced  tls.Certificate
}

func (m multiCertSelector) SelectCertificate(info tls.ClientHelloInfo) (tls.Certificate, error) {
	switch info.ServerName {
	case "p256.test":
		return m.c256, nil
	case "p384.test":
		return m.c384, nil
	case "ed25519.test":
		return m.ced, nil
	default:
		return tls.Certificate{}, errors.New("unknown SNI: " + info.ServerName)
	}
}

type quicHandler struct{}

func (h quicHandler) ServeQUIC(t *sgo.Context, conn quic.Conn) error {
	nursery (cn) {
		cn.Spawn(func(dt *sgo.Context) error {
			for {
				dg, err := conn.ReceiveDatagram()
				if err != nil {
					return nil
				}
				_ = conn.SendDatagram("dg:" + conn.ServerName() + ":" + dg)
			}
		})
		cn.Spawn(func(ut *sgo.Context) error {
			for {
				u, err := conn.AcceptUniStream()
				if err != nil {
					return nil
				}
				msg, rerr := u.ReadAll(4096)
				if rerr != nil {
					return nil
				}
				outU, oerr := conn.OpenUniStream()
				if oerr != nil {
					return nil
				}
				_ = io.WriteString(outU, "uni:"+msg)
				_ = outU.CloseWrite()
			}
		})
		for {
			s, err := conn.AcceptStream()
			if err != nil {
				cn.Cancel()
				break
			}
			cn.Spawn(func(st *sgo.Context) error {
				body := check s.ReadAll(1024 * 1024)
				sum := sha256.Sum256([]byte(body))
				reply := conn.ServerName() + "|" + strconv.Itoa(len(body)) + "|" + hex.EncodeToString(sum[:])
				check io.WriteString(s, reply)
				return s.CloseWrite()
			})
		}
	}
	return nil
}

func mintCert(ent *sgo.Entropy, kind, host string, now int) (tls.Certificate, []byte, error) {
	priv := x509.PrivateKey{}
	if kind == "ed25519" {
		priv = check x509.GenerateEd25519Key(ent)
	} else {
		priv = check x509.GenerateECDSAKey(kind, ent)
	}
	pub := check priv.Public()
	der := check x509.CreateCertificate(&x509.Certificate{
		SerialNumber:          []byte{1, 2, 3},
		Subject:               x509.Name{CommonName: host},
		NotBefore:             now - 3600,
		NotAfter:              now + 86400,
		KeyUsage:              x509.KeyUsageDigitalSignature | x509.KeyUsageCertSign,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
		IsCA:                  true,
		DNSNames:              []string{host},
	}, nil, pub, priv)
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: priv}, der, nil
}

func main(root *sgo.Context) error {
	args := root.Args()
	if len(args) != 1 {
		return errors.New("expected 1 arg: ca-bundle output filename inside dir")
	}
	dir := root.Dir("certs")
	ent := root.Entropy()
	clk := root.Clock()
	now := 1767323045

	c256, d256 := check mintCert(ent, "P-256", "p256.test", now)
	c384, d384 := check mintCert(ent, "P-384", "p384.test", now)
	ced, ded := check mintCert(ent, "ed25519", "ed25519.test", now)

	bundle := []byte{}
	bundle = append(bundle, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Headers: map[string]string{}, Bytes: d256})...)
	bundle = append(bundle, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Headers: map[string]string{}, Bytes: d384})...)
	bundle = append(bundle, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Headers: map[string]string{}, Bytes: ded})...)
	check dir.WriteFile(args[0], string(bundle))

	v4 := check root.ListenUDP("127.0.0.1:0")
	a4 := check v4.LocalAddr()
	v6, err6 := root.ListenUDP("[::1]:0")
	hasV6 := err6 == nil
	a6 := "none"
	if hasV6 {
		a6 = check v6.LocalAddr()
	}

	sel := multiCertSelector{c256: c256, c384: c384, ced: ced}
	check root.Stdout().WriteString("READY " + a4 + " " + a6 + "\n")

	sel4Ch := make(chan multiCertSelector, 1)
	sel4Ch <- sgo.Copy(sel)
	sel6Ch := make(chan multiCertSelector, 1)
	if hasV6 {
		sel6Ch <- sgo.Copy(sel)
	}

	nursery (n) {
		n.Spawn(func(t *sgo.Context) error {
			mySel := <-sel4Ch
			cfg := quic.ServerConfig{
				TLS: tls.ServerConfig{
					Selector:     mySel,
					NextProtos:   []string{"sgo-quic-test"},
					CipherSuites: []int{0x1301, 0x1303, 0x1302},
				},
				InitialStreamWindow: 65536,
				InitialConnWindow:   131072,
				MaxDatagramSize:     1200,
			}
			return quic.Serve(t, v4, ent, clk, cfg, quicHandler{})
		})
		if hasV6 {
			n.Spawn(func(t *sgo.Context) error {
				mySel := <-sel6Ch
				cfg := quic.ServerConfig{
					TLS: tls.ServerConfig{
						Selector:     mySel,
						NextProtos:   []string{"sgo-quic-test"},
						CipherSuites: []int{0x1301, 0x1303, 0x1302},
					},
					InitialStreamWindow: 65536,
					InitialConnWindow:   131072,
					MaxDatagramSize:     1200,
				}
				return quic.Serve(t, v6, ent, clk, cfg, quicHandler{})
			})
		}
	}
	return nil
}
'''

QUIC_CLIENT = r'''package main

import (
	"sgo"
	"std/crypto/sha256"
	"std/crypto/tls"
	"std/crypto/x509"
	"std/encoding/hex"
	"std/errors"
	"std/io"
	"std/net/quic"
	"std/strconv"
)

func makePayload(size int) string {
	b := make([]byte, size)
	for i := 0; i < size; i++ {
		b[i] = byte('a' + (i*31+7)%26)
	}
	return string(b)
}

func runOne(root *sgo.Context, ent *sgo.Entropy, clk *sgo.Clock, pool *x509.CertPool, addr, host string, suite, curve, payloadLen, fanout int) error {
	now := 1767323045
	pc := check root.DialUDP(addr)
	curves := []int{}
	wantCurve := tls.X25519MLKEM768
	if curve != 0 {
		curves = []int{curve}
		wantCurve = curve
	}
	nursery (n) {
		cfg := quic.ClientConfig{
			TLS: tls.Config{
				ServerName:       host,
				RootCAs:          pool,
				Time:             now,
				NextProtos:       []string{"sgo-quic-test"},
				CipherSuites:     []int{suite},
				CurvePreferences: curves,
			},
			InitialStreamWindow: 65536,
			InitialConnWindow:   131072,
			MaxDatagramSize:     1200,
		}
		conn := check quic.Connect(n, root, pc, addr, ent, clk, cfg)
		if conn.NegotiatedProtocol() != "sgo-quic-test" || conn.ServerName() != host {
			return errors.New("unexpected ALPN/SNI")
		}
		if conn.CurveID() != wantCurve {
			return errors.New("unexpected QUIC CurveID: " + strconv.Itoa(conn.CurveID()))
		}

		// Large flow-controlled stream crossing multiple MAX_STREAM_DATA / MAX_DATA windows.
		big := makePayload(payloadLen)
		wantSum := sha256.Sum256([]byte(big))
		wantReply := host + "|" + strconv.Itoa(payloadLen) + "|" + hex.EncodeToString(wantSum[:])

		nursery (work) {
			work.Spawn(func(t *sgo.Context) error {
				s := check conn.OpenStream()
				check io.WriteString(s, big)
				check s.CloseWrite()
				got := check s.ReadAll(4096)
				if got != wantReply {
					return errors.New("big stream mismatch: got " + got + " want " + wantReply)
				}
				return nil
			})
			for i := 0; i < fanout; i++ {
				idx := i
				work.Spawn(func(t *sgo.Context) error {
					msg := "stream-" + strconv.Itoa(idx) + "-" + host
					sum := sha256.Sum256([]byte(msg))
					exp := host + "|" + strconv.Itoa(len(msg)) + "|" + hex.EncodeToString(sum[:])
					s := check conn.OpenStream()
					check io.WriteString(s, msg)
					check s.CloseWrite()
					got := check s.ReadAll(4096)
					if got != exp {
						return errors.New("fanout stream mismatch")
					}
					return nil
				})
			}
			work.Spawn(func(t *sgo.Context) error {
				u := check conn.OpenUniStream()
				check io.WriteString(u, "hello-uni")
				check u.CloseWrite()
				inU := check conn.AcceptUniStream()
				got := check inU.ReadAll(4096)
				if got != "uni:hello-uni" {
					return errors.New("uni mismatch: " + got)
				}
				return nil
			})
			work.Spawn(func(t *sgo.Context) error {
				nursery (dn) {
					dn.Spawn(func(st *sgo.Context) error {
						for {
							if err := conn.SendDatagram("ping-dg"); err != nil {
								return nil
							}
							if err := st.Sleep(100); err != nil {
								return nil
							}
						}
					})
					got := check conn.ReceiveDatagram()
					dn.Cancel()
					if got != "dg:"+host+":ping-dg" {
						return errors.New("datagram mismatch: " + got)
					}
				}
				return nil
			})
		}

		check conn.Close(0, "ok")
		n.Cancel()
	}
	return nil
}

func main(root *sgo.Context) error {
	args := root.Args()
	if len(args) < 5 || len(args) > 6 {
		return errors.New("usage: ca-file addr host suiteHex payloadLen [curveID]")
	}
	dir := root.Dir("certs")
	pemData := check dir.ReadFile(args[0])

	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM([]byte(pemData)) {
		return errors.New("failed to parse CA bundle")
	}
	suite := 0x1301
	if args[3] == "1302" {
		suite = 0x1302
	} else if args[3] == "1303" {
		suite = 0x1303
	}
	payloadLen := check strconv.Atoi(args[4])
	curve := 0
	if len(args) == 6 {
		curve = check strconv.Atoi(args[5])
	}
	ent := root.Entropy()
	clk := root.Clock()
	check runOne(root, ent, clk, pool, args[1], args[2], suite, curve, payloadLen, 8)
	check root.Stdout().WriteString("OK " + args[2] + " " + args[3] + " " + args[4] + "\n")
	return nil
}
'''

H3_PROGRAM = r'''package main

import (
	"sgo"
	"std/crypto/tls"
	"std/crypto/x509"
	"std/errors"
	"std/fmt"
	"std/io"
	"std/net/http"
	"std/net/http3"
	"std/net/quic"
	"std/strconv"
)

type liveH3Handler struct{}

func (h liveH3Handler) ServeHTTP3(t *sgo.Context, w *http3.ResponseWriter, req *http3.Request) error {
	if req.Method == "GET" && req.Path == "/sse" {
		w.Header().Set("Content-Type", "text/event-stream")
		check w.WriteHeader(200)
		for i := 0; i < 4; i++ {
			check io.WriteString(w, "data: ev"+strconv.Itoa(i)+"\n\n")
		}
		return nil
	}
	if req.Method == "POST" && req.Path == "/upload" {
		body := check req.Body.ReadAll(512 * 1024)
		reqTr := ""
		if req.Body.Trailers() != nil {
			reqTr = req.Body.Trailers().Get("X-Checksum")
		}
		w.Header().Set("X-Got-Bytes", strconv.Itoa(len(body)))
		check w.WriteHeader(201)
		check io.WriteString(w, "stored:"+reqTr)
		tr := http.Header{}
		tr.Set("X-Status", "verified")
		return w.WriteTrailers(tr)
	}
	if req.Method == "CONNECT" && req.Protocol == "webtransport" && req.Path == "/wt" {
		sess := check w.AcceptWebTransport()
		nursery (sn) {
			sn.Spawn(func(dt *sgo.Context) error {
				dg, err := sess.ReceiveDatagram()
				if err != nil {
					return nil
				}
				return sess.SendDatagram("wt-dg:" + dg)
			})
			sn.Spawn(func(ut *sgo.Context) error {
				inU, err := sess.AcceptUniStream()
				if err != nil {
					return nil
				}
				msg := check inU.ReadAll(1024)
				outU := check sess.OpenUniStream()
				check io.WriteString(outU, "wt-uni:"+msg)
				return outU.CloseWrite()
			})
			// Also initiate a server->client 0x41 bidi stream to verify full bidirectional WebTransport.
			sn.Spawn(func(st *sgo.Context) error {
				s, err := sess.OpenStream()
				if err != nil {
					return nil
				}
				_ = io.WriteString(s, "srv-push")
				_ = s.CloseWrite()
				_, _ = s.ReadAll(1024)
				return nil
			})
			for {
				s, err := sess.AcceptStream()
				if err != nil {
					sn.Cancel()
					break
				}
				sn.Spawn(func(bt *sgo.Context) error {
					msg := check s.ReadAll(4096)
					check io.WriteString(s, "wt-bidi:"+msg)
					return s.CloseWrite()
				})
			}
		}
		return sess.Close(0, "ok")
	}
	if req.Method == "CONNECT" && req.Protocol == "webtransport" && req.Path == "/session" {
		check w.WriteHeader(200)
		s := w.Stream()
		for i := 0; i < 3; i++ {
			msg := check s.Read(64)
			check io.WriteString(s, "echo("+msg+")")
		}
		return s.CloseWrite()
	}
	check w.WriteHeader(404)
	check io.WriteString(w, "miss")
	return nil
}

func main(root *sgo.Context) error {
	ent := root.Entropy()
	clk := root.Clock()
	now := 1767323045

	priv := check x509.GenerateECDSAKey("P-256", ent)
	pub := check priv.Public()
	der := check x509.CreateCertificate(&x509.Certificate{
		SerialNumber:          []byte{9},
		Subject:               x509.Name{CommonName: "live-h3.test"},
		NotBefore:             now - 3600,
		NotAfter:              now + 86400,
		KeyUsage:              x509.KeyUsageDigitalSignature | x509.KeyUsageCertSign,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
		IsCA:                  true,
		DNSNames:              []string{"live-h3.test"},
	}, nil, pub, priv)
	ca := check x509.ParseCertificate(der)
	pool := x509.NewCertPool()
	pool.AddCert(ca)

	srvCert := tls.Certificate{Certificate: [][]byte{der}, PrivateKey: priv}
	srvPC := check root.ListenUDP("127.0.0.1:0")
	srvAddr := check srvPC.LocalAddr()
	cliPC := check root.DialUDP(srvAddr)

	certCh := make(chan tls.Certificate, 1)
	certCh <- sgo.Copy(srvCert)

	nursery (n) {
		n.Spawn(func(st *sgo.Context) error {
			cert := <-certCh
			srvCfg := http3.ServerConfig{
				QUIC: quic.ServerConfig{
					TLS: tls.ServerConfig{
						Certificates: []tls.Certificate{cert},
						CipherSuites: []int{0x1303, 0x1301},
					},
				},
				EnableConnectProtocol: true,
				EnableDatagrams:       true,
				EnableWebTransport:    true,
			}
			_ = http3.Serve(st, srvPC, ent, clk, srvCfg, liveH3Handler{})
			return nil
		})

		cliCfg := http3.ClientConfig{
			QUIC: quic.ClientConfig{
				TLS: tls.Config{
					ServerName:   "live-h3.test",
					RootCAs:      pool,
					Time:         now,
					CipherSuites: []int{0x1303},
				},
			},
			EnableConnectProtocol: true,
			EnableDatagrams:       true,
			EnableWebTransport:    true,
		}
		cc := check http3.Connect(n, root, cliPC, srvAddr, ent, clk, cliCfg)
		if cc.Conn().NegotiatedProtocol() != http3.ALPN {
			return errors.New("expected h3 ALPN")
		}
		if cc.Conn().CurveID() != tls.X25519MLKEM768 {
			return errors.New("expected default HTTP/3 X25519MLKEM768")
		}

		nursery (work) {
			work.Spawn(func(t *sgo.Context) error {
				resp := check cc.Do("GET", "live-h3.test", "/sse", nil, "")
				want := "data: ev0\n\ndata: ev1\n\ndata: ev2\n\ndata: ev3\n\n"
				if resp.Status != 200 || resp.Header.Get("Content-Type") != "text/event-stream" || resp.Body != want {
					return errors.New("SSE response mismatch: " + resp.Body)
				}
				return nil
			})
			work.Spawn(func(t *sgo.Context) error {
				rw := check cc.OpenRequest("POST", "https", "live-h3.test", "/upload", "", nil)
				chunk := make([]byte, 32768)
				for i := 0; i < len(chunk); i++ {
					chunk[i] = byte('A' + i%26)
				}
				check rw.Write(string(chunk))
				check rw.Write(string(chunk))
				tr := http.Header{}
				tr.Set("X-Checksum", "sha-ok")
				check rw.WriteTrailers(tr)
				check rw.CloseWrite()
				sr := check rw.Response()
				body := check sr.Body.ReadAll(4096)
				if sr.Status != 201 || sr.Header.Get("X-Got-Bytes") != "65536" || body != "stored:sha-ok" {
					return errors.New("upload response mismatch: " + body)
				}
				if sr.Body.Trailers() == nil || sr.Body.Trailers().Get("X-Status") != "verified" {
					return errors.New("upload trailer mismatch")
				}
				return nil
			})
			work.Spawn(func(t *sgo.Context) error {
				rw := check cc.OpenRequest("CONNECT", "https", "live-h3.test", "/session", "webtransport", nil)
				sr := check rw.Response()
				if sr.Status != 200 {
					return errors.New("CONNECT status != 200")
				}
				s := sr.Stream
				for i := 0; i < 3; i++ {
					msg := "m" + strconv.Itoa(i)
					check io.WriteString(s, msg)
					got := check s.Read(64)
					if got != "echo("+msg+")" {
						return errors.New("CONNECT tunnel mismatch: " + got)
					}
				}
				return s.CloseWrite()
			})
			work.Spawn(func(t *sgo.Context) error {
				sess := check cc.OpenWebTransport("live-h3.test", "/wt", nil)
				nursery (wn) {
					wn.Spawn(func(wt *sgo.Context) error {
						s1 := check sess.OpenStream()
						check io.WriteString(s1, "control")
						check s1.CloseWrite()
						got := check s1.ReadAll(1024)
						if got != "wt-bidi:control" {
							return errors.New("WT control mismatch: " + got)
						}
						return nil
					})
					wn.Spawn(func(wt *sgo.Context) error {
						s2 := check sess.OpenStream()
						check io.WriteString(s2, "admin-status")
						check s2.CloseWrite()
						got := check s2.ReadAll(1024)
						if got != "wt-bidi:admin-status" {
							return errors.New("WT realtime mismatch: " + got)
						}
						return nil
					})
					wn.Spawn(func(wt *sgo.Context) error {
						srvSt := check sess.AcceptStream()
						got := check srvSt.ReadAll(1024)
						if got != "srv-push" {
							return errors.New("WT server-opened bidi mismatch: " + got)
						}
						check io.WriteString(srvSt, "ack")
						return srvSt.CloseWrite()
					})
					wn.Spawn(func(wt *sgo.Context) error {
						u := check sess.OpenUniStream()
						check io.WriteString(u, "ping")
						check u.CloseWrite()
						inU := check sess.AcceptUniStream()
						got := check inU.ReadAll(1024)
						if got != "wt-uni:ping" {
							return errors.New("WT uni mismatch: " + got)
						}
						return nil
					})
					wn.Spawn(func(wt *sgo.Context) error {
						check sess.SendDatagram("d1")
						got := check sess.ReceiveDatagram()
						if got != "wt-dg:d1" {
							return errors.New("WT datagram mismatch: " + got)
						}
						return nil
					})
				}
				return sess.Close(0, "done")
			})
		}

		check cc.Close()
		n.Cancel()
	}

	check fmt.Fprintf(root.Stdout(), "H3-LIVE-OK\n", nil)
	return nil
}
'''


def start_lossy_udp_proxy(target_addr, drop_indices):
    host, port_s = target_addr.rsplit(":", 1)
    target = (host, int(port_s))
    proxy_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    proxy_sock.bind(("127.0.0.1", 0))
    proxy_sock.setblocking(False)
    back_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    back_sock.bind(("127.0.0.1", 0))
    back_sock.setblocking(False)
    stop_ev = threading.Event()
    stats = {"dropped": 0, "forwarded": 0}

    def loop():
        client_addr = None
        seq = 0
        while not stop_ev.is_set():
            r, _, _ = select.select([proxy_sock, back_sock], [], [], 0.05)
            for s in r:
                data, peer = s.recvfrom(65535)
                seq += 1
                if s is proxy_sock:
                    client_addr = peer
                    if seq in drop_indices:
                        stats["dropped"] += 1
                        continue
                    back_sock.sendto(data, target)
                    stats["forwarded"] += 1
                else:
                    if client_addr is None:
                        continue
                    if seq in drop_indices:
                        stats["dropped"] += 1
                        continue
                    proxy_sock.sendto(data, client_addr)
                    stats["forwarded"] += 1
        proxy_sock.close()
        back_sock.close()

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    addr = f"127.0.0.1:{proxy_sock.getsockname()[1]}"
    return addr, stop_ev, t, stats


def main():
    sgo = find_sgo()
    ver = spec_version()
    workdir = tempfile.mkdtemp(prefix="sgo-quic-h3-")
    srv_proc = None
    try:
        run_dir = os.path.join(workdir, "run")
        os.makedirs(run_dir, exist_ok=True)
        srv_mod = (
            f"module example.com/quic-srv\n\nsgo {ver}\n"
            "grant listen udp:127.0.0.1:*\n"
            "grant listen udp:[::1]:*\n"
            "grant connect udp:127.0.0.1:*\n"
            "grant connect udp:[::1]:*\n"
            f"grant dir certs {run_dir} rw\n"
            "grant entropy\n"
            "grant clock\n"
        )
        cli_mod = (
            f"module example.com/quic-cli\n\nsgo {ver}\n"
            "grant connect udp:127.0.0.1:*\n"
            "grant connect udp:[::1]:*\n"
            f"grant dir certs {run_dir} ro\n"
            "grant entropy\n"
            "grant clock\n"
        )
        h3_mod = (
            f"module example.com/h3-live\n\nsgo {ver}\n"
            "grant listen udp:127.0.0.1:*\n"
            "grant connect udp:127.0.0.1:*\n"
            "grant entropy\n"
            "grant clock\n"
        )
        srv_bin = build_sgo(sgo, workdir, "quic-srv", srv_mod, QUIC_SERVER)
        cli_bin = build_sgo(sgo, workdir, "quic-cli", cli_mod, QUIC_CLIENT)
        h3_bin = build_sgo(sgo, workdir, "h3-live", h3_mod, H3_PROGRAM)
        srv_proc = subprocess.Popen(
            [srv_bin, "ca.pem"],
            cwd=run_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        ready = srv_proc.stdout.readline().strip()
        if not ready.startswith("READY "):
            err = srv_proc.stderr.read()
            sys.exit(f"test-quic-h3: server failed to start: {ready!r}\n{err}")
        _, a4, a6 = ready.split()

        # 1. All 3 TLS 1.3 cipher suites + ECDSA P-256 / P-384 / Ed25519 + X25519MLKEM768 (default)
        #    & SecP384r1MLKEM1024 (explicit multi-packet Initial) + 300 KiB flow-controlled stream.
        cases = [
            (a4, "p256.test", "1301", "300000", ""),
            (a4, "p384.test", "1302", "200000", ""),
            (a4, "p384.test", "1302", "100000", "4589"),
            (a4, "ed25519.test", "1303", "300000", ""),
        ]
        if a6 != "none":
            cases.append((a6, "ed25519.test", "1301", "150000", ""))
        for addr, host, suite, plen, curve in cases:
            cmd = [cli_bin, "ca.pem", addr, host, suite, plen] + ([curve] if curve else [])
            r = subprocess.run(cmd, cwd=run_dir, capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                sys.exit(f"test-quic-h3: client ({addr}, {host}, {suite}, {curve}) failed:\n{r.stdout}\n{r.stderr}")

        # 2. Simulated packet loss (handshake + application packets dropped) proving RFC 9002 PTO recovery.
        drop_set = {2, 5, 9, 14, 21, 30}
        proxy_addr, stop_ev, proxy_thr, stats = start_lossy_udp_proxy(a4, drop_set)
        try:
            r = subprocess.run([cli_bin, "ca.pem", proxy_addr, "p256.test", "1301", "65536"], cwd=run_dir, capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                sys.exit(f"test-quic-h3: lossy client failed:\n{r.stdout}\n{r.stderr}")
        finally:
            stop_ev.set()
            proxy_thr.join(timeout=2)
        if stats["dropped"] < len(drop_set):
            sys.exit(f"test-quic-h3: expected >= {len(drop_set)} dropped packets, got {stats}")

        # 3. Live UDP HTTP/3 (SSE, streaming POST+trailers, Extended CONNECT tunnel).
        r = subprocess.run([h3_bin], cwd=run_dir, capture_output=True, text=True, timeout=30)
        if r.returncode != 0 or r.stdout.strip() != "H3-LIVE-OK":
            sys.exit(f"test-quic-h3: h3-live failed (rc={r.returncode}):\n{r.stdout}\n{r.stderr}")

        print(f"test-quic-h3: PASS (quic={len(cases)} cases, lossy-dropped={stats['dropped']}, h3=ok)")
    finally:
        if srv_proc is not None:
            srv_proc.terminate()
            try:
                srv_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                srv_proc.kill()
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
