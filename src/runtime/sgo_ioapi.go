// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// Package sgo entry points of the file and network adapters (src/sgo/io.go; W09, D52–D59).

package runtime

import "unsafe"

// sgoIOError is an I/O error as package sgo returns it (D56): its kind, the operation, and the
// bytes transferred before it. A Cancelled error also counts as a cancellation (sgoIsCancelled).
type sgoIOError struct {
	kind, op, msg string
	progress      int
	deadline      bool // a Cancelled operation ended by a deadline (D162)
	interrupted   bool // a Cancelled operation ended by an interrupt (D179)
}

func (e *sgoIOError) Error() string {
	s := e.kind + ": " + e.op
	if e.msg != "" {
		s = e.msg + " (" + e.op + ")"
	}
	if e.progress > 0 {
		s += " after " + sgoItoa(uint64(e.progress)) + " bytes"
	}
	return s
}

// sgoIOResult converts a runtime I/O result to the error package sgo returns (nil for nil).
func sgoIOResult(e *sgoIOErr, op string) error {
	if e == nil {
		return nil
	}
	r := &sgoIOError{kind: e.kind, op: op, progress: e.progress}
	if e.kind == "Cancelled" {
		if c := sgoTaskCancellation(sgoCurrent()); c != nil {
			r.msg = c.Error()
			r.deadline = sgoIsDeadline(c)
			r.interrupted = sgoIsInterrupted(c)
		}
	}
	return r
}

//go:linkname sgo_ioInfo sgo.runtime_ioInfo
func sgo_ioInfo(err error) (progress int, noEffect, eof bool) {
	e, ok := any(err).(*sgoIOError)
	if !ok {
		return 0, false, false
	}
	// IOError leaves the effect unknown, and PathRaced reports an effect that happened (W12 R6);
	// every other kind with no progress had none.
	return e.progress, e.progress == 0 && e.kind != "IOError" && e.kind != "PathRaced", e.kind == "EOF"
}

//go:linkname sgo_dirGrant sgo.runtime_dirGrant
func sgo_dirGrant(name string) (g int, ro, ok bool) {
	for i := range sgoDirGrants {
		if sgoDirGrants[i].name != "" && sgoDirGrants[i].name == name { // argument slots have no name (D181)
			return i, sgoDirGrants[i].ro, true
		}
	}
	return 0, false, false
}

//go:linkname sgo_dirIsDir sgo.runtime_dirIsDir
func sgo_dirIsDir(g int, path string) error { return sgoIOResult(sgoDirIsDir(g, path), "Dir.Sub") }

//go:linkname sgo_dirStat sgo.runtime_dirStat
func sgo_dirStat(g int, path string) (int, int, bool, error) {
	sz, mt, isDir, e := sgoDirStat(g, path)
	return sz, mt, isDir, sgoIOResult(e, "Dir.Stat")
}

//go:linkname sgo_dirMkdir sgo.runtime_dirMkdir
func sgo_dirMkdir(g int, path string) error { return sgoIOResult(sgoDirMkdir(g, path), "Dir.Mkdir") }

//go:linkname sgo_dirRemove sgo.runtime_dirRemove
func sgo_dirRemove(g int, path string) error {
	return sgoIOResult(sgoDirRemove(g, path), "Dir.Remove")
}

//go:linkname sgo_dirRename sgo.runtime_dirRename
func sgo_dirRename(g int, oldpath, newpath string) error {
	return sgoIOResult(sgoDirRename(g, oldpath, newpath), "Dir.Rename")
}

//go:linkname sgo_dirSync sgo.runtime_dirSync
func sgo_dirSync(g int, path string) error {
	return sgoIOResult(sgoDirSync(g, path), "Dir.Sync")
}

//go:linkname sgo_dirOpen sgo.runtime_dirOpen
func sgo_dirOpen(task, nurs unsafe.Pointer, g int, path string, mode int) (unsafe.Pointer, error) {
	op := "Dir.Open"
	switch mode {
	case sgoOpenCreate:
		op = "Dir.Create"
	case sgoOpenRW:
		op = "Dir.OpenRW"
	}
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, op)
	h, e := sgoDirOpenGrant(g, path, mode)
	if e != nil {
		return nil, sgoIOResult(e, op)
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_dirLock sgo.runtime_dirLock
func sgo_dirLock(task, nurs unsafe.Pointer, g int, path string) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Dir.Lock")
	h, e := sgoDirLock(g, path)
	if e != nil {
		return nil, sgoIOResult(e, "Dir.Lock")
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_dirReadFile sgo.runtime_dirReadFile
func sgo_dirReadFile(g int, path string) (string, error) {
	s, e := sgoDirReadFile(g, path)
	return s, sgoIOResult(e, "Dir.ReadFile")
}

//go:linkname sgo_dirWriteFile sgo.runtime_dirWriteFile
func sgo_dirWriteFile(g int, path, data string) error {
	return sgoIOResult(sgoDirWriteFile(g, path, data), "Dir.WriteFile")
}

// sgoReadOp names a read of h for messages: "Conn.op" or "File.op".
func sgoReadOp(h *sgoHandle, op string) string {
	switch h.kind {
	case sgoHConn:
		return "Conn." + op
	case sgoHStdin:
		return "Stdin." + op
	}
	return "File." + op
}

//go:linkname sgo_read sgo.runtime_read
func sgo_read(h unsafe.Pointer, max int) (string, error) {
	hh := (*sgoHandle)(h)
	op := sgoReadOp(hh, "Read")
	s, e := sgoBufRead(hh, max, op)
	return s, sgoIOResult(e, op)
}

//go:linkname sgo_readLine sgo.runtime_readLine
func sgo_readLine(h unsafe.Pointer, max int) (string, error) {
	hh := (*sgoHandle)(h)
	op := sgoReadOp(hh, "ReadLine")
	s, e := sgoReadLine(hh, max, op)
	return s, sgoIOResult(e, op)
}

//go:linkname sgo_readAll sgo.runtime_readAll
func sgo_readAll(h unsafe.Pointer, max int) (string, error) {
	hh := (*sgoHandle)(h)
	op := sgoReadOp(hh, "ReadAll")
	s, e := sgoReadAll(hh, max, op)
	return s, sgoIOResult(e, op)
}

//go:linkname sgo_isTooLong sgo.runtime_isTooLong
func sgo_isTooLong(err error) bool {
	e, ok := any(err).(*sgoIOError)
	return ok && e.kind == "TooLong"
}

//go:linkname sgo_isLocked sgo.runtime_isLocked
func sgo_isLocked(err error) bool {
	e, ok := any(err).(*sgoIOError)
	return ok && e.kind == "Locked"
}

//go:linkname sgo_ioWrite sgo.runtime_ioWrite
func sgo_ioWrite(h unsafe.Pointer, s string) (int, error) {
	hh := (*sgoHandle)(h)
	if hh.kind == sgoHConn {
		n, e := sgoConnWrite(hh, s)
		return n, sgoIOResult(e, "Conn.Write")
	}
	n, e := sgoFileWrite(hh, s)
	return n, sgoIOResult(e, "File.Write")
}

//go:linkname sgo_fileSize sgo.runtime_fileSize
func sgo_fileSize(h unsafe.Pointer) (int, error) {
	n, e := sgoFileSize((*sgoHandle)(h))
	return n, sgoIOResult(e, "File.Size")
}

//go:linkname sgo_fileStat sgo.runtime_fileStat
func sgo_fileStat(h unsafe.Pointer) (int, int, bool, error) {
	sz, mt, isDir, e := sgoFileStat((*sgoHandle)(h))
	return sz, mt, isDir, sgoIOResult(e, "File.Stat")
}

//go:linkname sgo_fileSync sgo.runtime_fileSync
func sgo_fileSync(h unsafe.Pointer) error {
	return sgoIOResult(sgoFileSync((*sgoHandle)(h)), "File.Sync")
}

//go:linkname sgo_fileReadAt sgo.runtime_fileReadAt
func sgo_fileReadAt(h unsafe.Pointer, off, limit int) (string, error) {
	s, e := sgoFileReadAt((*sgoHandle)(h), off, limit)
	return s, sgoIOResult(e, "File.ReadAt")
}

//go:linkname sgo_fileWriteAt sgo.runtime_fileWriteAt
func sgo_fileWriteAt(h unsafe.Pointer, off int, s string) (int, error) {
	n, e := sgoFileWriteAt((*sgoHandle)(h), off, s)
	return n, sgoIOResult(e, "File.WriteAt")
}

//go:linkname sgo_fileTruncate sgo.runtime_fileTruncate
func sgo_fileTruncate(h unsafe.Pointer, size int) error {
	return sgoIOResult(sgoFileTruncate((*sgoHandle)(h), size), "File.Truncate")
}

//go:linkname sgo_close sgo.runtime_close
func sgo_close(h unsafe.Pointer, op string) error {
	return sgoIOResult(sgoHandleClose((*sgoHandle)(h)), op)
}

//go:linkname sgo_dial sgo.runtime_dial
func sgo_dial(task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Dial")
	g, ok := sgoNetGrantFor(addr, false)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "Dial " + quoteKind(addr) + ": no connect grant for this endpoint", ""}))
	}
	if g.host != "" {
		panic(error(&sgoFailure{"MissingCapability", "Dial " + quoteKind(addr) + ": a host name is dialed through a Dialer after Resolve", ""}))
	}
	return sgoDialGrantInto(&g, "Dial", l, n, b)
}

// sgoDialGrantInto connects to the endpoint of connect grant g; the connection is a resource of
// the scope (n, b), whose list l was checked before the effect. Dial and Dialer.Dial come here.
func sgoDialGrantInto(g *sgoNetGrant, op string, l *sgoResList, n *sgoScope, b *sgoTask) (unsafe.Pointer, error) {
	var h *sgoHandle
	var e *sgoIOErr
	if sgoLab != nil {
		h, e = sgoFakeDial(g) // lab runs: the run's loopback network (D58)
	} else {
		h, e = sgoNetConnect(g)
	}
	if e != nil {
		return nil, sgoIOResult(e, op)
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_listen sgo.runtime_listen
func sgo_listen(task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Listen")
	g, ok := sgoNetGrantFor(addr, true)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "Listen " + quoteKind(addr) + ": no listen grant for this endpoint", ""}))
	}
	var h *sgoHandle
	var e *sgoIOErr
	if sgoLab != nil {
		h, e = sgoFakeListen(&g)
	} else {
		h, e = sgoNetListen(&g)
	}
	if e != nil {
		return nil, sgoIOResult(e, "Listen")
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_accept sgo.runtime_accept
func sgo_accept(h, task, nurs unsafe.Pointer) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "Listener.Accept")
	c, e := sgoNetAccept((*sgoHandle)(h))
	if e != nil {
		return nil, sgoIOResult(e, "Listener.Accept")
	}
	sgoResPlace(c, l, n, b)
	return unsafe.Pointer(c), nil
}

//go:linkname sgo_dirList sgo.runtime_dirList
func sgo_dirList(g int, path string) ([]string, error) {
	names, e := sgoDirList(g, path)
	return names, sgoIOResult(e, "Dir.List")
}

//go:linkname sgo_peerUID sgo.runtime_peerUID
func sgo_peerUID(h unsafe.Pointer) (int, error) {
	uid, e := sgoNetPeerUID((*sgoHandle)(h))
	return uid, sgoIOResult(e, "Conn.PeerUID")
}

//go:linkname sgo_peerAddr sgo.runtime_peerAddr
func sgo_peerAddr(h unsafe.Pointer) (string, error) {
	addr, e := sgoNetPeerAddr((*sgoHandle)(h))
	return addr, sgoIOResult(e, "Conn.PeerAddr")
}

//go:linkname sgo_connLocalAddr sgo.runtime_connLocalAddr
func sgo_connLocalAddr(h unsafe.Pointer) (string, error) {
	addr, e := sgoNetConnLocalAddr((*sgoHandle)(h))
	return addr, sgoIOResult(e, "Conn.LocalAddr")
}

//go:linkname sgo_listenerAddr sgo.runtime_listenerAddr
func sgo_listenerAddr(h unsafe.Pointer) (string, error) {
	addr, e := sgoNetListenerAddr((*sgoHandle)(h))
	return addr, sgoIOResult(e, "Listener.Addr")
}

//go:linkname sgo_listenUDP sgo.runtime_listenUDP
func sgo_listenUDP(task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "ListenUDP")
	g, ok := sgoNetGrantForUDP(addr, true)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "ListenUDP " + quoteKind(addr) + ": no udp listen grant covers this endpoint", ""}))
	}
	var h *sgoHandle
	var e *sgoIOErr
	if sgoLab != nil {
		h, e = sgoFakeListenUDP(&g)
	} else {
		h, e = sgoNetListenUDP(&g)
	}
	if e != nil {
		return nil, sgoIOResult(e, "ListenUDP")
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_dialUDP sgo.runtime_dialUDP
func sgo_dialUDP(task, nurs unsafe.Pointer, addr string) (unsafe.Pointer, error) {
	n, b := sgoScopeOf(task, nurs)
	l := sgoResTarget(n, b, "DialUDP")
	g, ok := sgoNetGrantForUDP(addr, false)
	if !ok {
		panic(error(&sgoFailure{"MissingCapability", "DialUDP " + quoteKind(addr) + ": no udp connect grant covers this endpoint", ""}))
	}
	return sgoDialUDPGrantInto(&g, "DialUDP", l, n, b)
}

func sgoDialUDPGrantInto(g *sgoNetGrant, op string, l *sgoResList, n *sgoScope, b *sgoTask) (unsafe.Pointer, error) {
	var h *sgoHandle
	var e *sgoIOErr
	if sgoLab != nil {
		h, e = sgoFakeDialUDP(g)
	} else {
		h, e = sgoNetDialUDP(g)
	}
	if e != nil {
		return nil, sgoIOResult(e, op)
	}
	sgoResPlace(h, l, n, b)
	return unsafe.Pointer(h), nil
}

//go:linkname sgo_udpReadFrom sgo.runtime_udpReadFrom
func sgo_udpReadFrom(h unsafe.Pointer, limit int) (string, string, error) {
	data, peer, e := sgoNetUDPReadFrom((*sgoHandle)(h), limit)
	return data, peer, sgoIOResult(e, "PacketConn.ReadFrom")
}

//go:linkname sgo_udpWriteTo sgo.runtime_udpWriteTo
func sgo_udpWriteTo(h unsafe.Pointer, data, addr string) (int, error) {
	n, e := sgoNetUDPWriteTo((*sgoHandle)(h), data, addr)
	return n, sgoIOResult(e, "PacketConn.WriteTo")
}

//go:linkname sgo_udpLocalAddr sgo.runtime_udpLocalAddr
func sgo_udpLocalAddr(h unsafe.Pointer) (string, error) {
	addr, e := sgoNetUDPLocalAddr((*sgoHandle)(h))
	return addr, sgoIOResult(e, "PacketConn.LocalAddr")
}

//go:linkname sgo_udpPeerAddr sgo.runtime_udpPeerAddr
func sgo_udpPeerAddr(h unsafe.Pointer) (string, error) {
	addr, e := sgoNetUDPPeerAddr((*sgoHandle)(h))
	return addr, sgoIOResult(e, "PacketConn.PeerAddr")
}
