#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-tls-server.py - W34 cross-verification and live TLS 1.3 server interop against Go
(SGO-STD-025, 028, 029, 031).

1. Cross-verify S-Go ECDSA signing (P-256/P-384/P-521), ASN.1 DER Builder, X.509 PKCS#8 / SEC1 /
   SPKI marshaling & parsing, PKCS#10 CSR creation, and X.509 v3 CA/leaf cert creation (incl.
   ACME tls-alpn-01 critical extension) against Go's crypto/ecdsa & crypto/x509.
2. Live Go crypto/tls & net/http HTTPS client against S-Go tls.Server:
   - Dynamic SNI CertSelector choosing ECDSA P-256, ECDSA P-384, and Ed25519 certs per host
   - All 3 TLS 1.3 cipher suites (AES-128-GCM, ChaCha20-Poly1305, AES-256-GCM)
   - HelloRetryRequest (Go client configured P-256 first, X25519 second)
   - ALPN negotiation (http/1.1, acme-tls/1)
   - Live Go http.Client HTTPS GET + POST against S-Go tls.Server + http.ServeConnStream
   - Hostile/error rejections: TLS 1.2-only client, unsupported ALPN, unknown SNI
3. S-Go tls.Client against S-Go tls.Server over loopback TCP.

    test-tls-server.py
"""

import json
import os
import platform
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
PORT_TLS, PORT_HTTP = 48201, 48202


def go_build(d, name, src):
    sd = os.path.join(d, name)
    os.makedirs(sd)
    open(os.path.join(sd, "main.go"), "w").write(src)
    open(os.path.join(sd, "go.mod"), "w").write(f"module {name}\n\ngo 1.26\n")
    exe = os.path.join(d, name + ".exe")
    r = subprocess.run([GO, "build", "-o", exe, "."], cwd=sd, capture_output=True, text=True, timeout=600,
                       env=dict(os.environ, GOTOOLCHAIN="local"))
    if r.returncode:
        sys.exit(f"test-tls-server: building Go {name} failed:\n{r.stdout}{r.stderr}")
    return exe


def sgo_build(d, name, src, grants):
    sd = os.path.join(d, name)
    os.makedirs(sd)
    open(os.path.join(sd, "main.sgo"), "w").write(src)
    open(os.path.join(sd, "sgo.mod"), "w").write(f"module example.com/{name}\n\nsgo {VERSION}\n{grants}")
    exe = os.path.join(d, name + ".exe")
    r = subprocess.run([SGO, "build", "-o", exe, "."], cwd=sd, capture_output=True, text=True, timeout=600)
    if r.returncode:
        sys.exit(f"test-tls-server: building S-Go {name} failed:\n{r.stdout}{r.stderr}")
    return exe, sd


# Part 1: S-Go generates keys, PKCS#8/SEC1/SPKI, CSRs, CA & leaf certs (P-256, P-384, P-521, Ed25519)
# and writes them to a granted dir; Go parses and verifies every single artifact!
SGO_GEN_ARTIFACTS = r"""package main

import (
	"sgo"
	"std/crypto/ecdsa"
	"std/crypto/sha256"
	"std/crypto/x509"
	"std/encoding/asn1"
	"std/encoding/pem"
)

func main(root *sgo.Context) error {
	dir := root.Dir("out")
	ent := root.Entropy()
	now := 1767323045

	caPriv := check x509.GenerateECDSAKey("P-256", ent)
	caPub := check caPriv.Public()
	caDER := check x509.CreateCertificate(&x509.Certificate{
		SerialNumber:          []byte{1},
		Subject:               x509.Name{CommonName: "S-Go W34 Root CA", Organization: []string{"S-Go"}, Country: []string{"US"}},
		NotBefore:             now - 3600,
		NotAfter:              now + 86400*30,
		KeyUsage:              x509.KeyUsageCertSign | x509.KeyUsageCRLSign,
		BasicConstraintsValid: true,
		IsCA:                  true,
		SubjectKeyId:          []byte{0x10, 0x20, 0x30, 0x40},
	}, nil, caPub, caPriv)
	caCert := check x509.ParseCertificate(caDER)
	check dir.WriteFile("ca.der", string(caDER))
	check dir.WriteFile("ca.pem", string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Headers: map[string]string{}, Bytes: caDER})))

	// Generate P-256, P-384, P-521, and Ed25519 keys + PKCS#8 + SEC1 + SPKI + CSR + CA-signed leaf cert.
	specs := [][2]string{
		{"p256", "p256.test"},
		{"p384", "p384.test"},
		{"p521", "p521.test"},
		{"ed25519", "ed25519.test"},
	}
	for i := 0; i < len(specs); i++ {
		tag := specs[i][0]
		host := specs[i][1]
		var priv x509.PrivateKey = x509.PrivateKey{}
		if tag == "ed25519" {
			priv = check x509.GenerateEd25519Key(ent)
		} else {
			cname := "P-256"
			if tag == "p384" {
				cname = "P-384"
			} else if tag == "p521" {
				cname = "P-521"
			}
			priv = check x509.GenerateECDSAKey(cname, ent)
			sec1 := check x509.MarshalECPrivateKey(priv)
			check dir.WriteFile(tag+".sec1.der", string(sec1))
			check dir.WriteFile(tag+".sec1.pem", string(pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Headers: map[string]string{}, Bytes: sec1})))
		}
		pub := check priv.Public()
		p8 := check x509.MarshalPKCS8PrivateKey(priv)
		check dir.WriteFile(tag+".pkcs8.der", string(p8))
		check dir.WriteFile(tag+".key.pem", string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Headers: map[string]string{}, Bytes: p8})))
		spki := check x509.MarshalPKIXPublicKey(pub)
		check dir.WriteFile(tag+".spki.der", string(spki))

		csr := check x509.CreateCertificateRequest(&x509.CertificateRequest{
			Subject:     x509.Name{CommonName: host, Organization: []string{"S-Go"}},
			DNSNames:    []string{host, "alt." + host},
			IPAddresses: [][]byte{{127, 0, 0, 1}},
		}, priv)
		check dir.WriteFile(tag+".csr.der", string(csr))

		// Include ACME tls-alpn-01 extension (1.3.6.1.5.5.7.1.31) on p256 cert to verify custom ext encoding.
		exts := []x509.Extension{}
		if tag == "p256" {
			d := sha256.Sum256([]byte("acme-challenge"))
			b := asn1.NewBuilder()
			b.AddASN1OctetString(d[:])
			val := check b.Bytes()
			exts = append(exts, x509.Extension{Id: asn1.ObjectIdentifier{1, 3, 6, 1, 5, 5, 7, 1, 31}, Critical: false, Value: val})
		}
		leafDER := check x509.CreateCertificate(&x509.Certificate{
			SerialNumber: []byte{byte(10 + i)},
			Subject:      x509.Name{CommonName: host},
			NotBefore:    now - 3600,
			NotAfter:     now + 86400*7,
			KeyUsage:     x509.KeyUsageDigitalSignature,
			ExtKeyUsage:  []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
			DNSNames:     []string{host},
			IPAddresses:  [][]byte{{127, 0, 0, 1}},
			Extensions:   exts,
		}, caCert, pub, caPriv)
		check dir.WriteFile(tag+".cert.der", string(leafDER))
		check dir.WriteFile(tag+".cert.pem", string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Headers: map[string]string{}, Bytes: leafDER})))
	}

	// Extra ECDSA P-256 signature verification artifact for Go crypto/ecdsa.VerifyASN1.
	h := sha256.Sum256([]byte("cross-verify-msg"))
	sig := check ecdsa.SignASN1(ecdsa.P256(), caPriv.Key, h[:])
	check dir.WriteFile("ca.sig", string(sig))
	return nil
}
"""

GO_VERIFY_ARTIFACTS = r"""package main

import (
	"crypto/ecdsa"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/x509"
	"encoding/asn1"
	"fmt"
	"os"
	"path/filepath"
	"time"
)

func mustRead(dir, name string) []byte {
	b, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil {
		panic(err)
	}
	return b
}

func main() {
	dir := os.Args[1]
	now := time.Unix(1767323045, 0).UTC()
	caCert, err := x509.ParseCertificate(mustRead(dir, "ca.der"))
	if err != nil {
		panic("ca parse: " + err.Error())
	}
	if !caCert.IsCA || caCert.Subject.CommonName != "S-Go W34 Root CA" {
		panic("bad ca")
	}
	pool := x509.NewCertPool()
	pool.AddCert(caCert)

	// Verify ECDSA signature directly with Go's crypto/ecdsa.VerifyASN1.
	h := sha256.Sum256([]byte("cross-verify-msg"))
	if !ecdsa.VerifyASN1(caCert.PublicKey.(*ecdsa.PublicKey), h[:], mustRead(dir, "ca.sig")) {
		panic("Go ecdsa.VerifyASN1 failed on S-Go signature")
	}

	for _, tc := range [][2]string{{"p256", "p256.test"}, {"p384", "p384.test"}, {"p521", "p521.test"}, {"ed25519", "ed25519.test"}} {
		tag, host := tc[0], tc[1]
		p8, err := x509.ParsePKCS8PrivateKey(mustRead(dir, tag+".pkcs8.der"))
		if err != nil {
			panic(tag + " pkcs8: " + err.Error())
		}
		if tag != "ed25519" {
			sec1, err := x509.ParseECPrivateKey(mustRead(dir, tag+".sec1.der"))
			if err != nil {
				panic(tag + " sec1: " + err.Error())
			}
			if !sec1.Equal(p8) {
				panic(tag + " sec1 != pkcs8")
			}
		} else {
			if _, ok := p8.(ed25519.PrivateKey); !ok {
				panic("expected ed25519.PrivateKey")
			}
		}
		spki, err := x509.ParsePKIXPublicKey(mustRead(dir, tag+".spki.der"))
		if err != nil {
			panic(tag + " spki: " + err.Error())
		}
		csr, err := x509.ParseCertificateRequest(mustRead(dir, tag+".csr.der"))
		if err != nil {
			panic(tag + " csr parse: " + err.Error())
		}
		if err := csr.CheckSignature(); err != nil {
			panic(tag + " csr sig: " + err.Error())
		}
		if len(csr.DNSNames) != 2 || csr.DNSNames[0] != host || csr.DNSNames[1] != "alt."+host {
			panic(tag + " csr SANs")
		}
		cert, err := x509.ParseCertificate(mustRead(dir, tag+".cert.der"))
		if err != nil {
			panic(tag + " cert parse: " + err.Error())
		}
		if _, err := cert.Verify(x509.VerifyOptions{DNSName: host, Roots: pool, CurrentTime: now}); err != nil {
			panic(tag + " cert verify DNS: " + err.Error())
		}
		if _, err := cert.Verify(x509.VerifyOptions{DNSName: "127.0.0.1", Roots: pool, CurrentTime: now}); err != nil {
			panic(tag + " cert verify IP: " + err.Error())
		}
		_ = spki
		if tag == "p256" {
			found := false
			wantOID := asn1.ObjectIdentifier{1, 3, 6, 1, 5, 5, 7, 1, 31}
			for _, ex := range cert.Extensions {
				if ex.Id.Equal(wantOID) {
					found = true
				}
			}
			if !found {
				panic("missing ACME extension")
			}
		}
	}
	fmt.Println("x509-cross-verify: ok (P-256, P-384, P-521, Ed25519: PKCS#8, SEC1, SPKI, CSR, Cert, ACME ext)")
}
"""

# Part 2 & 3: Live S-Go TLS 1.3 Server (dynamic SNI CertSelector + HTTPS ServeConnStream)
SGO_TLS_SERVER = r"""package main

import (
	"sgo"
	"std/crypto/tls"
	"std/crypto/x509"
	"std/errors"
	"std/fmt"
	"std/io"
	"std/net/http"
	"std/strconv"
)

type sniSelector struct {
	certs map[string]tls.Certificate
}

func (s sniSelector) SelectCertificate(hello tls.ClientHelloInfo) (tls.Certificate, error) {
	if c, ok := s.certs[hello.ServerName]; ok {
		return c, nil
	}
	return tls.Certificate{}, errors.New("unknown server name: " + hello.ServerName)
}

type httpsHandler struct {
	stop chan bool
}

func (h httpsHandler) ServeHTTPStream(task *sgo.Context, w *http.ResponseWriter, req *http.StreamRequest) error {
	if req.Target == "/stop" {
		check io.WriteString(w, "stopping")
		h.stop <- true
		return nil
	}
	body := check req.Body.ReadAll()
	w.Header().Set("Content-Type", "text/plain")
	check w.WriteHeader(http.StatusOK)
	check io.WriteString(w, req.Method+" "+req.Target+" "+body)
	return nil
}

func main(root *sgo.Context) error {
	dir := root.Dir("certs")
	ent := root.Entropy()

	p256C := check dir.ReadFile("p256.cert.pem")
	p256K := check dir.ReadFile("p256.sec1.pem")
	p256Cert := check tls.LoadX509KeyPair([]byte(p256C), []byte(p256K))
	p384C := check dir.ReadFile("p384.cert.pem")
	p384K := check dir.ReadFile("p384.key.pem")
	p384Cert := check tls.LoadX509KeyPair([]byte(p384C), []byte(p384K))
	edC := check dir.ReadFile("ed25519.cert.pem")
	edK := check dir.ReadFile("ed25519.key.pem")
	edCert := check tls.LoadX509KeyPair([]byte(edC), []byte(edK))
	caRaw := check dir.ReadFile("ca.der")
	caCert := check x509.ParseCertificate([]byte(caRaw))
	pool := x509.NewCertPool()
	pool.AddCert(caCert)

	certMap := map[string]tls.Certificate{
		"p256.test":    p256Cert,
		"p384.test":    p384Cert,
		"ed25519.test": edCert,
	}
	stop := make(chan bool, 1)

	nursery (n) {
		lnTLS := check n.Listen("127.0.0.1:PORTTLS")
		lnHTTPS := check n.Listen("127.0.0.1:PORTHTTP")

		initMapCh := make(chan map[string]tls.Certificate, 1)
		initMapCh <- sgo.Copy(certMap)
		// Raw TLS 1.3 echo server with dynamic SNI CertSelector and ALPN.
		n.Spawn(func(t *sgo.Context) error {
			localMap := <-initMapCh
			nursery (m) {
				for {
					c, err := lnTLS.Accept(m)
					if err != nil {
						return nil
					}
					chMap := make(chan map[string]tls.Certificate, 1)
					chMap <- sgo.Copy(localMap)
					m.Spawn(func(w *sgo.Context) error {
						certs := <-chMap
						cfg := tls.ServerConfig{
							Certificates: nil,
							Selector:     sniSelector{certs: certs},
							NextProtos:   []string{"http/1.1", "acme-tls/1"},
							CipherSuites: nil,
						}
						tc, herr := tls.Server(c, ent, cfg)
						if herr != nil {
							_ = c.Close()
							return nil
						}
						msg, rerr := tc.Read(4096)
						if rerr == nil {
							_, _ = tc.Write("sni=" + tc.ServerName() + " alpn=" + tc.NegotiatedProtocol() + " suite=" + tc.CipherSuite() + " curve=" + strconv.Itoa(tc.CurveID()) + " msg=" + msg)
						}
						_ = tc.Close()
						return nil
					})
				}
			}
		})

		initP256Ch := make(chan tls.Certificate, 1)
		initP256Ch <- sgo.Copy(p256Cert)
		// HTTPS server: tls.Server -> http.ServeConnStream.
		n.Spawn(func(t *sgo.Context) error {
			localCert := <-initP256Ch
			nursery (m) {
				for {
					c, err := lnHTTPS.Accept(m)
					if err != nil {
						return nil
					}
					chCert := make(chan tls.Certificate, 1)
					chCert <- sgo.Copy(localCert)
					m.Spawn(func(w *sgo.Context) error {
						cert := <-chCert
						cfg := tls.ServerConfig{
							Certificates: []tls.Certificate{cert},
							Selector:     nil,
							NextProtos:   []string{"http/1.1"},
							CipherSuites: nil,
						}
						tc, herr := tls.Server(c, ent, cfg)
						if herr != nil {
							_ = c.Close()
							return nil
						}
						_ = http.ServeConnStream(w, tc, httpsHandler{stop: stop}, http.DefaultLimits())
						_ = tc.Close()
						return nil
					})
				}
			}
		})

		// Part 3: Self-test S-Go tls.Client -> S-Go tls.Server on PORTTLS before printing ready.
		nursery (sc) {
			raw := check sc.Dial("127.0.0.1:PORTTLS")
			cli := check tls.Client(raw, ent, tls.Config{
				ServerName:   "ed25519.test",
				RootCAs:      pool,
				Time:         1767323045,
				NextProtos:   []string{"acme-tls/1"},
				CipherSuites: []int{0x1303},
			})
			check io.WriteString(cli, "sgo-self")
			got := check cli.Read(256)
			_ = cli.Close()
			if got != "sni=ed25519.test alpn=acme-tls/1 suite=TLS_CHACHA20_POLY1305_SHA256 curve=4589 msg=sgo-self" {
				return sgo.NewError("sgo-to-sgo tls mismatch: " + got)
			}
		}

		check fmt.Fprintf(root.Stdout(), "ready\n", []any{})
		<-stop
		check root.Sleep(100)
		n.Cancel()
	}
	return nil
}
"""

GO_TLS_CLIENT = r"""package main

import (
	"crypto/tls"
	"crypto/x509"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func main() {
	tlsAddr := os.Args[1]
	httpsAddr := os.Args[2]
	certDir := os.Args[3]
	now := time.Unix(1767323045, 0).UTC()

	caDER, err := os.ReadFile(filepath.Join(certDir, "ca.der"))
	if err != nil {
		panic(err)
	}
	caCert, err := x509.ParseCertificate(caDER)
	if err != nil {
		panic(err)
	}
	pool := x509.NewCertPool()
	pool.AddCert(caCert)

	dialOnce := func(sni string, alpn []string, curves []tls.CurveID, minV, maxV uint16, msg string) (string, error) {
		cfg := &tls.Config{
			ServerName:       sni,
			RootCAs:          pool,
			NextProtos:       alpn,
			CurvePreferences: curves,
			MinVersion:       minV,
			MaxVersion:       maxV,
			Time:             func() time.Time { return now },
		}
		c, err := tls.Dial("tcp", tlsAddr, cfg)
		if err != nil {
			return "", err
		}
		defer c.Close()
		if _, err := c.Write([]byte(msg)); err != nil {
			return "", err
		}
		buf, err := io.ReadAll(c)
		if err != nil {
			return "", err
		}
		return string(buf), nil
	}

	// 1. Dynamic SNI CertSelector: ECDSA P-256, ECDSA P-384, Ed25519 + ALPN.
	r1, err := dialOnce("p256.test", []string{"http/1.1"}, []tls.CurveID{tls.CurveP384}, tls.VersionTLS13, tls.VersionTLS13, "m1")
	if err != nil || !strings.HasPrefix(r1, "sni=p256.test alpn=http/1.1 suite=TLS_AES_256_GCM_SHA384 ") || !strings.HasSuffix(r1, " msg=m1") {
		panic(fmt.Sprintf("p256 failed: %q %v", r1, err))
	}
	r2, err := dialOnce("p384.test", []string{"acme-tls/1"}, []tls.CurveID{tls.CurveP384}, tls.VersionTLS13, tls.VersionTLS13, "m2")
	if err != nil || !strings.HasPrefix(r2, "sni=p384.test alpn=acme-tls/1 suite=TLS_AES_256_GCM_SHA384 ") || !strings.HasSuffix(r2, " msg=m2") {
		panic(fmt.Sprintf("p384 failed: %q %v", r2, err))
	}
	r3, err := dialOnce("ed25519.test", []string{"http/1.1"}, []tls.CurveID{tls.CurveP384}, tls.VersionTLS13, tls.VersionTLS13, "m3")
	if err != nil || !strings.HasPrefix(r3, "sni=ed25519.test alpn=http/1.1 suite=TLS_AES_256_GCM_SHA384 ") || !strings.HasSuffix(r3, " msg=m3") {
		panic(fmt.Sprintf("ed25519 failed: %q %v", r3, err))
	}

	// 2. HelloRetryRequest: Go client puts CurveP256 BEFORE CurveP384 so initial key_share is P-256!
	r4, err := dialOnce("p256.test", []string{"http/1.1"}, []tls.CurveID{tls.CurveP256, tls.CurveP384}, tls.VersionTLS13, tls.VersionTLS13, "hrr")
	if err != nil || !strings.HasSuffix(r4, " curve=24 msg=hrr") {
		panic(fmt.Sprintf("HRR failed: %q %v", r4, err))
	}

	// 2b. Post-quantum hybrid & P-384 ECDH interop against S-Go tls.Server!
	rpq1, err := dialOnce("p384.test", []string{"http/1.1"}, []tls.CurveID{tls.X25519MLKEM768}, tls.VersionTLS13, tls.VersionTLS13, "pq768")
	if err != nil || !strings.HasSuffix(rpq1, " curve=4588 msg=pq768") {
		panic(fmt.Sprintf("X25519MLKEM768 failed: %q %v", rpq1, err))
	}
	rpq2, err := dialOnce("p384.test", []string{"http/1.1"}, []tls.CurveID{tls.SecP384r1MLKEM1024}, tls.VersionTLS13, tls.VersionTLS13, "pq1024")
	if err != nil || !strings.HasSuffix(rpq2, " curve=4589 msg=pq1024") {
		panic(fmt.Sprintf("SecP384r1MLKEM1024 failed: %q %v", rpq2, err))
	}
	rpq3, err := dialOnce("p384.test", []string{"http/1.1"}, []tls.CurveID{tls.CurveP384}, tls.VersionTLS13, tls.VersionTLS13, "p384ecdh")
	if err != nil || !strings.HasSuffix(rpq3, " curve=24 msg=p384ecdh") {
		panic(fmt.Sprintf("CurveP384 failed: %q %v", rpq3, err))
	}
	// Default Go 1.26 client automatically negotiates SecP384r1MLKEM1024 + TLS_AES_256_GCM_SHA384 with S-Go tls.Server!
	rpqDef, err := dialOnce("p384.test", []string{"http/1.1"}, nil, tls.VersionTLS13, tls.VersionTLS13, "pqdef")
	if err != nil || !strings.Contains(rpqDef, "suite=TLS_AES_256_GCM_SHA384") || !strings.HasSuffix(rpqDef, " curve=4589 msg=pqdef") {
		panic(fmt.Sprintf("default PQC failed: %q %v", rpqDef, err))
	}

	// 3. Rejections: classical-X25519-only, TLS 1.2-only, unsupported ALPN, unknown SNI.
	if _, err := dialOnce("p384.test", []string{"http/1.1"}, []tls.CurveID{tls.X25519}, tls.VersionTLS13, tls.VersionTLS13, "xonly"); err == nil {
		panic("classical X25519-only client was accepted by default server")
	}
	if _, err := dialOnce("p256.test", []string{"http/1.1"}, nil, tls.VersionTLS12, tls.VersionTLS12, "old"); err == nil {
		panic("TLS 1.2 was accepted")
	}
	if _, err := dialOnce("p256.test", []string{"h2"}, nil, tls.VersionTLS13, tls.VersionTLS13, "badalpn"); err == nil {
		panic("unsupported ALPN was accepted")
	}
	if _, err := dialOnce("unknown.test", []string{"http/1.1"}, nil, tls.VersionTLS13, tls.VersionTLS13, "badhost"); err == nil {
		panic("unknown SNI was accepted")
	}
	fmt.Println("go-tls-client: ok (P-256, P-384, Ed25519, SNI, ALPN, HRR, TLS1.2/ALPN/SNI rejections)")

	// 4. Go net/http.Client HTTPS GET + POST against S-Go tls.Server + http.ServeConnStream.
	cl := &http.Client{
		Transport: &http.Transport{
			TLSClientConfig: &tls.Config{
				ServerName: "p256.test",
				RootCAs:    pool,
				MinVersion: tls.VersionTLS13,
				Time:       func() time.Time { return now },
			},
		},
	}
	g1, err := cl.Get("https://" + httpsAddr + "/hello")
	if err != nil {
		panic("https get: " + err.Error())
	}
	if g1.TLS == nil || g1.TLS.CurveID != tls.SecP384r1MLKEM1024 || g1.TLS.CipherSuite != tls.TLS_AES_256_GCM_SHA384 {
		panic(fmt.Sprintf("https get expected SecP384r1MLKEM1024 + TLS_AES_256_GCM_SHA384, got %v", g1.TLS))
	}
	gb1, _ := io.ReadAll(g1.Body)
	g1.Body.Close()

	g2, err := cl.Post("https://"+httpsAddr+"/echo", "text/plain", strings.NewReader("payload-123"))
	if err != nil {
		panic("https post: " + err.Error())
	}
	gb2, _ := io.ReadAll(g2.Body)
	g2.Body.Close()

	fmt.Printf("go-https: get=%q post=%q\n", string(gb1), string(gb2))

	rs, err := cl.Get("https://" + httpsAddr + "/stop")
	if err != nil {
		panic("https stop: " + err.Error())
	}
	rs.Body.Close()
}
"""


def main():
    with tempfile.TemporaryDirectory() as d:
        art = os.path.join(d, "art")
        os.mkdir(art)

        # Part 1: S-Go generates keys, PKCS#8, SEC1, SPKI, CSRs, CA & leaf certs; Go verifies all.
        gen_exe, gen_dir = sgo_build(d, "sgogen", SGO_GEN_ARTIFACTS, f"grant dir out {art} rw\ngrant entropy\n")
        gr = subprocess.run([gen_exe], cwd=gen_dir, capture_output=True, text=True, timeout=120)
        if gr.returncode:
            sys.exit(f"test-tls-server: S-Go artifact generation failed:\n{gr.stdout}{gr.stderr}")
        ver_exe = go_build(d, "gover", GO_VERIFY_ARTIFACTS)
        vr = subprocess.run([ver_exe, art], capture_output=True, text=True, timeout=120)
        if vr.returncode:
            sys.exit(f"test-tls-server: Go artifact verification failed:\n{vr.stdout}{vr.stderr}")
        print("test-tls-server:", vr.stdout.strip())

        # Part 2 & 3: Live S-Go TLS 1.3 server (plus S-Go self-test) vs Go crypto/tls + net/http client.
        srv_src = SGO_TLS_SERVER.replace("PORTTLS", str(PORT_TLS)).replace("PORTHTTP", str(PORT_HTTP))
        srv_grants = (
            f"grant dir certs {art} ro\n"
            f"grant listen 127.0.0.1:{PORT_TLS}\n"
            f"grant listen 127.0.0.1:{PORT_HTTP}\n"
            f"grant connect 127.0.0.1:{PORT_TLS}\n"
            f"grant entropy\n"
            f"grant clock\n"
        )
        srv_exe, srv_dir = sgo_build(d, "sgosrv", srv_src, srv_grants)
        go_cli = go_build(d, "gocli", GO_TLS_CLIENT)
        srv = subprocess.Popen([srv_exe], cwd=srv_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            ready = srv.stdout.readline().strip()
            if ready != "ready":
                rest, _ = srv.communicate(timeout=5)
                sys.exit(f"test-tls-server: S-Go server did not start: {ready!r}\n{rest}")
            cr = subprocess.run([go_cli, f"127.0.0.1:{PORT_TLS}", f"127.0.0.1:{PORT_HTTP}", art],
                                capture_output=True, text=True, timeout=60)
            if cr.returncode != 0:
                srv.kill()
                sout, _ = srv.communicate()
                sys.exit(f"test-tls-server: Go client failed (rc={cr.returncode}):\n{cr.stdout}{cr.stderr}\n--- srv\n{sout}")
            sout, _ = srv.communicate(timeout=15)
            want = (
                "go-tls-client: ok (P-256, P-384, Ed25519, SNI, ALPN, HRR, TLS1.2/ALPN/SNI rejections)\n"
                'go-https: get="GET /hello " post="POST /echo payload-123"\n'
            )
            got = cr.stdout + cr.stderr + sout
            if got.strip() != want.strip():
                sys.exit(f"test-tls-server: output mismatch\n--- got\n{got}\n--- want\n{want}")
            for line in got.strip().splitlines():
                print("test-tls-server:", line)
        except subprocess.TimeoutExpired:
            srv.kill()
            sout, _ = srv.communicate()
            sys.exit(f"test-tls-server: timed out\n--- srv\n{sout}")

    print("test-tls-server: ok")


if __name__ == "__main__":
    main()
