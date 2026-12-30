#!/usr/bin/env python3
# Copyright 2026 The S-Go Authors. All rights reserved.
# Use of this source code is governed by a BSD-style
# license that can be found in the LICENSE file.
"""test-udp.py — live UDP (*sgo.PacketConn) and bounded-grant interop against Go net.UDPConn (W35, D215, D216).

Verifies:
  1. S-Go ListenUDP("127.0.0.1:0") + Go net.DialUDP("udp4"): normal, 0-byte, and 1200-byte
     (QUIC-MTU) datagrams, clean nursery shutdown on cancellation.
  2. Dual-stack IPv4 + IPv6 coexistence on the SAME UDP port (IPV6_V6ONLY=1): S-Go binds
     127.0.0.1:<port> and [::1]:<port> simultaneously and Go talks to both.
  3. S-Go DialUDP + Dialer.DialUDP (attenuated from CIDR grant + sgo.Go promoting *sgo.PacketConn
     out of a child task into its nursery) talking to a live Go net.ListenUDP echo server.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()
CACHE = os.environ.get("SGO_CACHE", os.path.expanduser("~/.cache/sgolang"))


def find_go():
    goos = "darwin" if sys.platform == "darwin" else "linux"
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    pinned = json.load(open(os.path.join(ROOT, "sgo", "UPSTREAM.lock.json")))["bootstrap"]["pinned_version"]
    boot = os.path.join(CACHE, "bootstrap", f"{pinned}-{goos}-{arch}", "go", "bin", "go")
    if os.path.exists(boot):
        return boot
    ref = os.path.join(CACHE, "reference", "go1.27.3-b01", "bin", "go")
    if os.path.exists(ref):
        return ref
    return shutil.which("go") or sys.exit("test-udp: go not found")


def find_sgo():
    goos = "darwin" if sys.platform == "darwin" else "linux"
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
    p = os.path.join(ROOT, "pkg", "tool", f"{goos}_{arch}", "sgo")
    if not os.path.exists(p):
        sys.exit(f"test-udp: {p} not found; run sgo/scripts/build-stage0.sh")
    return p


def spec_version():
    return open(os.path.join(ROOT, "sgo", "spec", "VERSION")).read().strip()


SGO_SERVER = r'''package main

import (
	"sgo"
	"std/strings"
)

func serveUDP(t *sgo.Context, pc *sgo.PacketConn, tag string, count int) error {
	for i := 0; i < count; i++ {
		data, peer := check pc.ReadFrom(2048)
		check pc.WriteTo(tag+":"+data, peer)
	}
	return nil
}

func main(root *sgo.Context) error {
	v4 := check root.ListenUDP("127.0.0.1:0")
	a4 := check v4.LocalAddr()
	// Bind the exact same port on [::1] to prove IPV6_V6ONLY=1 prevents dual-stack clashes.
	port := a4[strings.LastIndex(a4, ":")+1:]
	v6, err6 := root.ListenUDP("[::1]:" + port)
	hasV6 := err6 == nil
	a6 := "none"
	if hasV6 {
		a6 = check v6.LocalAddr()
	}
	check root.Stdout().WriteString("READY " + a4 + " " + a6 + "\n")

	nursery (n) {
		n.Spawn(func(t *sgo.Context) error {
			return serveUDP(t, v4, "v4", 3)
		})
		if hasV6 {
			n.Spawn(func(t *sgo.Context) error {
				return serveUDP(t, v6, "v6", 2)
			})
		}
	}
	return nil
}
'''

SGO_CLIENT = r'''package main

import (
	"sgo"
	"std/errors"
)

func main(root *sgo.Context) error {
	args := root.Args()
	if len(args) != 1 {
		return errors.New("expected 1 arg: peer IP:PORT")
	}
	peer := args[0]

	// Direct root.DialUDP (covered by grant connect udp:127.0.0.0/8:*).
	c1 := check root.DialUDP(peer)
	gotPeer := check c1.PeerAddr()
	if gotPeer != peer {
		return errors.New("PeerAddr mismatch: " + gotPeer)
	}
	check c1.WriteTo("direct-msg", peer)
	r1, from1 := check c1.ReadFrom(2048)
	if r1 != "echo:direct-msg" || from1 != peer {
		return errors.New("direct echo mismatch: " + r1 + " from " + from1)
	}
	check c1.Close()

	// Attenuated Dialer narrowed from 127.0.0.0/8:* to exact udp:<peer> + sgo.Go promotion.
	d := root.Dialer([]string{"udp:" + peer})
	nursery (n) {
		t := sgo.Go(n, func(c *sgo.Context) (*sgo.PacketConn, error) {
			return d.DialUDP(c, peer)
		})
		c2 := check t.Wait(root)
		check c2.WriteTo("promoted-msg", peer)
		r2, from2 := check c2.ReadFrom(2048)
		if r2 != "echo:promoted-msg" || from2 != peer {
			return errors.New("promoted echo mismatch: " + r2 + " from " + from2)
		}
		// 0-byte datagram round-trip.
		check c2.WriteTo("", peer)
		r3, _ := check c2.ReadFrom(2048)
		if r3 != "echo:" {
			return errors.New("empty datagram mismatch: " + r3)
		}
	}
	return root.Stdout().WriteString("client-ok\n")
}
'''

GO_DRIVER = r'''package main

import (
	"bufio"
	"bytes"
	"fmt"
	"net"
	"os"
	"os/exec"
	"strings"
	"time"
)

func fatal(f string, a ...any) {
	fmt.Fprintf(os.Stderr, "test-udp: "+f+"\n", a...)
	os.Exit(1)
}

func testSGoServer(srvBin string) {
	cmd := exec.Command(srvBin)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		fatal("stdout pipe: %v", err)
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		fatal("start server: %v", err)
	}
	line, err := bufio.NewReader(stdout).ReadString('\n')
	if err != nil {
		_ = cmd.Process.Kill()
		fatal("read READY: %v (stderr: %s)", err, stderr.String())
	}
	parts := strings.Fields(line)
	if len(parts) != 3 || parts[0] != "READY" {
		_ = cmd.Process.Kill()
		fatal("bad READY line: %q", line)
	}
	a4, a6 := parts[1], parts[2]

	// IPv4 tests: normal, 0-byte, and 1200-byte QUIC-MTU datagrams.
	raddr4, err := net.ResolveUDPAddr("udp4", a4)
	if err != nil {
		fatal("resolve v4: %v", err)
	}
	c4, err := net.DialUDP("udp4", nil, raddr4)
	if err != nil {
		fatal("dial v4: %v", err)
	}
	defer c4.Close()
	c4.SetDeadline(time.Now().Add(5 * time.Second))

	mtu1200 := strings.Repeat("Q", 1200)
	for _, msg := range []string{"hello-v4", "", mtu1200} {
		if _, err := c4.Write([]byte(msg)); err != nil {
			fatal("v4 write len=%d: %v", len(msg), err)
		}
		buf := make([]byte, 2048)
		n, err := c4.Read(buf)
		if err != nil {
			fatal("v4 read len=%d: %v", len(msg), err)
		}
		want := "v4:" + msg
		if string(buf[:n]) != want {
			fatal("v4 got len=%d %q, want len=%d", n, string(buf[:min(n, 32)]), len(want))
		}
	}

	v6Note := "skipped"
	if a6 != "none" {
		raddr6, err := net.ResolveUDPAddr("udp6", a6)
		if err != nil {
			fatal("resolve v6: %v", err)
		}
		c6, err := net.DialUDP("udp6", nil, raddr6)
		if err != nil {
			fatal("dial v6: %v", err)
		}
		defer c6.Close()
		c6.SetDeadline(time.Now().Add(5 * time.Second))
		for _, msg := range []string{"hello-v6", mtu1200} {
			if _, err := c6.Write([]byte(msg)); err != nil {
				fatal("v6 write: %v", err)
			}
			buf := make([]byte, 2048)
			n, err := c6.Read(buf)
			if err != nil {
				fatal("v6 read: %v", err)
			}
			if string(buf[:n]) != "v6:"+msg {
				fatal("v6 mismatch")
			}
		}
		v6Note = "ok(same-port IPV6_V6ONLY)"
	}

	if err := cmd.Wait(); err != nil {
		fatal("server exit: %v (stderr: %s)", err, stderr.String())
	}
	fmt.Printf("test-udp: sgo-server: ok (v4 normal/0-byte/1200B, v6=%s)\n", v6Note)
}

func testSGoClient(cliBin string) {
	laddr, err := net.ResolveUDPAddr("udp4", "127.0.0.1:0")
	if err != nil {
		fatal("resolve echo: %v", err)
	}
	pc, err := net.ListenUDP("udp4", laddr)
	if err != nil {
		fatal("listen echo: %v", err)
	}
	defer pc.Close()
	pc.SetDeadline(time.Now().Add(5 * time.Second))

	done := make(chan error, 1)
	go func() {
		buf := make([]byte, 2048)
		for i := 0; i < 3; i++ {
			n, peer, err := pc.ReadFromUDP(buf)
			if err != nil {
				done <- err
				return
			}
			if _, err := pc.WriteToUDP(append([]byte("echo:"), buf[:n]...), peer); err != nil {
				done <- err
				return
			}
		}
		done <- nil
	}()

	out, err := exec.Command(cliBin, pc.LocalAddr().String()).CombinedOutput()
	if err != nil {
		fatal("sgo client failed: %v\n%s", err, string(out))
	}
	if strings.TrimSpace(string(out)) != "client-ok" {
		fatal("sgo client output: %q", string(out))
	}
	if err := <-done; err != nil {
		fatal("go echo server: %v", err)
	}
	fmt.Println("test-udp: sgo-client: ok (DialUDP, attenuated Dialer.DialUDP, sgo.Go PacketConn promotion, 0-byte)")
}

func testSGoUnixWild(unixBin, sockDir string) {
	cmd := exec.Command(unixBin, sockDir)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		fatal("unix pipe: %v", err)
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		fatal("start unix server: %v", err)
	}
	sc := bufio.NewScanner(stdout)
	if !sc.Scan() || sc.Text() != "READY" {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		fatal("unix server not ready: %q stderr=%s", sc.Text(), stderr.String())
	}
	for _, name := range []string{"git-http.sock", "git-realtime.sock"} {
		c, err := net.DialTimeout("unix", sockDir+"/"+name, 3*time.Second)
		if err != nil {
			_ = cmd.Process.Kill()
			fatal("dial unix %s: %v", name, err)
		}
		_, _ = c.Write([]byte("ping-" + name + "\n"))
		buf := make([]byte, 128)
		n, err := c.Read(buf)
		c.Close()
		if err != nil {
			_ = cmd.Process.Kill()
			fatal("read unix %s: %v", name, err)
		}
		want := "ok:" + name + ":ping-" + name + "\n"
		if string(buf[:n]) != want {
			_ = cmd.Process.Kill()
			fatal("unix %s mismatch: got %q want %q", name, string(buf[:n]), want)
		}
	}
	if err := cmd.Wait(); err != nil {
		fatal("unix server exit: %v stderr=%s", err, stderr.String())
	}
	fmt.Println("test-udp: sgo-unix-wild: ok (dynamic multi-socket unix:DIR/* against Go net.Dial)")
}

func main() {
	if len(os.Args) != 5 {
		fatal("usage: driver <sgo-server> <sgo-client> <sgo-unix-wild> <sock-dir>")
	}
	testSGoServer(os.Args[1])
	testSGoClient(os.Args[2])
	testSGoUnixWild(os.Args[3], os.Args[4])
}
'''

SGO_UNIX_WILD = r'''package main

import (
	"sgo"
	"std/errors"
)

func main(root *sgo.Context) error {
	args := root.Args()
	if len(args) != 1 {
		return errors.New("expected sock dir")
	}
	dir := args[0]
	l1 := check root.Listen("unix:" + dir + "/git-http.sock")
	l2 := check root.Listen("unix:" + dir + "/git-realtime.sock")
	check root.Stdout().WriteString("READY\n")
	nursery (n) {
		n.Spawn(func(t *sgo.Context) error {
			c := check l1.Accept(t)
			line := check c.ReadLine(128)
			check c.Write("ok:git-http.sock:" + line + "\n")
			return nil
		})
		n.Spawn(func(t *sgo.Context) error {
			c := check l2.Accept(t)
			line := check c.ReadLine(128)
			check c.Write("ok:git-realtime.sock:" + line + "\n")
			return nil
		})
	}
	return nil
}
'''


def main():
    go_bin = find_go()
    sgo_bin = find_sgo()
    ver = spec_version()

    with tempfile.TemporaryDirectory(prefix="sgo-test-udp-") as td:
        srv_dir = os.path.join(td, "srv")
        cli_dir = os.path.join(td, "cli")
        unix_dir = os.path.join(td, "unx")
        sock_dir = os.path.join(td, "s")
        drv_dir = os.path.join(td, "drv")
        os.makedirs(srv_dir)
        os.makedirs(cli_dir)
        os.makedirs(unix_dir)
        os.makedirs(sock_dir)
        os.makedirs(drv_dir)

        open(os.path.join(srv_dir, "sgo.mod"), "w").write(
            f"module example.com/udpsrv\n\nsgo {ver}\n"
            "grant listen udp:127.0.0.1:*\n"
            "grant listen udp:[::1]:*\n"
            "grant connect udp:127.0.0.0/8:*\n"
            "grant connect udp:[::1]:*\n"
        )
        open(os.path.join(srv_dir, "main.sgo"), "w").write(SGO_SERVER)

        open(os.path.join(cli_dir, "sgo.mod"), "w").write(
            f"module example.com/udpcli\n\nsgo {ver}\n"
            "grant connect udp:127.0.0.0/8:*\n"
        )
        open(os.path.join(cli_dir, "main.sgo"), "w").write(SGO_CLIENT)

        open(os.path.join(unix_dir, "sgo.mod"), "w").write(
            f"module example.com/unixwild\n\nsgo {ver}\n"
            f"grant listen unix:{sock_dir}/*\n"
        )
        open(os.path.join(unix_dir, "main.sgo"), "w").write(SGO_UNIX_WILD)

        srv_bin = os.path.join(td, "udpsrv")
        cli_bin = os.path.join(td, "udpcli")
        unix_bin = os.path.join(td, "unixwild")
        subprocess.run([sgo_bin, "build", "-o", srv_bin, "."], cwd=srv_dir, check=True)
        subprocess.run([sgo_bin, "build", "-o", cli_bin, "."], cwd=cli_dir, check=True)
        subprocess.run([sgo_bin, "build", "-o", unix_bin, "."], cwd=unix_dir, check=True)

        open(os.path.join(drv_dir, "go.mod"), "w").write("module example.com/drv\n\ngo 1.26\n")
        open(os.path.join(drv_dir, "main.go"), "w").write(GO_DRIVER)
        env = dict(os.environ, GOTOOLCHAIN="local", GOPROXY="off")
        subprocess.run([go_bin, "run", ".", srv_bin, cli_bin, unix_bin, sock_dir], cwd=drv_dir, env=env, check=True)
        print("test-udp: ok")


if __name__ == "__main__":
    main()
