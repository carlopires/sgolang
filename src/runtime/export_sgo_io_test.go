// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// Test hooks for the S-Go file adapters (W09).

package runtime

// SGoResolve opens the grant directory dir (from the working directory, as the runtime does once
// at start) and resolves path in it for reading. It returns the inode of the resolved object, or
// an error kind.
func SGoResolve(dir, path string) (uint64, string) {
	root := sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)
	if root < 0 {
		return 0, "no grant directory"
	}
	defer sgoCloseFD(root)
	fd, kind := sgoResolve(root, path, sgoO_RDONLY, 0)
	if kind != "" {
		return 0, kind
	}
	id, _, _ := sgoFdID(fd)
	sgoCloseFD(fd)
	return id.ino, ""
}

type SGoHandle = sgoHandle

func sgoIOErrKind(e *sgoIOErr) string {
	if e == nil {
		return ""
	}
	return e.kind
}

// SGoDirOpen opens grant directory dir as a Dir handle of the calling task (ro: read-only grant).
func SGoDirOpen(dir string, ro bool) *SGoHandle {
	fd := sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)
	if fd < 0 {
		return nil
	}
	h := sgoHandleNew(sgoHDir, fd, dir)
	h.readOnly = ro
	return h
}

func SGoDirFile(h *SGoHandle, path string, write bool) (*SGoHandle, string) {
	mode := sgoOpenRead
	if write {
		mode = sgoOpenCreate
	}
	f, e := sgoDirOpenFile(h, path, mode)
	return f, sgoIOErrKind(e)
}
func SGoDirOpenRW(h *SGoHandle, path string) (*SGoHandle, string) {
	f, e := sgoDirOpenFile(h, path, sgoOpenRW)
	return f, sgoIOErrKind(e)
}
func SGoDirLock(h *SGoHandle, path string) (*SGoHandle, string) {
	l, e := sgoDirLockFile(h, path)
	return l, sgoIOErrKind(e)
}
func SGoFileReadAt(h *SGoHandle, off, limit int) (string, string) {
	s, e := sgoFileReadAt(h, off, limit)
	return s, sgoIOErrKind(e)
}
func SGoFileWriteAt(h *SGoHandle, off int, s string) (int, string) {
	n, e := sgoFileWriteAt(h, off, s)
	return n, sgoIOErrKind(e)
}
func SGoFileTruncate(h *SGoHandle, size int) string {
	return sgoIOErrKind(sgoFileTruncate(h, size))
}
func SGoFileRead(h *SGoHandle, max int) (string, string) {
	s, e := sgoFileRead(h, max)
	return s, sgoIOErrKind(e)
}
func SGoFileWrite(h *SGoHandle, s string) (int, string) {
	n, e := sgoFileWrite(h, s)
	return n, sgoIOErrKind(e)
}
func SGoFileSize(h *SGoHandle) (int, string) {
	n, e := sgoFileSize(h)
	return n, sgoIOErrKind(e)
}
func SGoFileStat(h *SGoHandle) (int, int, bool, string) {
	sz, mt, isDir, e := sgoFileStat(h)
	return sz, mt, isDir, sgoIOErrKind(e)
}
func SGoDirStat(dir, path string) (int, int, bool, string) {
	sgoDirGrants = append(sgoDirGrants[:0], sgoDirGrant{name: "t", fd: sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)})
	defer func() { sgoCloseFD(sgoDirGrants[0].fd); sgoDirGrants = sgoDirGrants[:0] }()
	sz, mt, isDir, e := sgoDirStat(0, path)
	return sz, mt, isDir, sgoIOErrKind(e)
}
func SGoHandleClose(h *SGoHandle) string { return sgoIOErrKind(sgoHandleClose(h)) }
func SGoHandleFD(h *SGoHandle) int32     { return h.fd }

// SGoOpenHandles counts the resources of the current task's body (SGO-RES-001).
func SGoOpenHandles() (n int) {
	l := &sgoCurrent().res
	lock(&l.lock)
	for h := l.first; h != nil; h = h.next {
		n++
	}
	unlock(&l.lock)
	return n
}

// SGoAdopt makes h a resource of nursery s, as an acquiring call naming s does.
func SGoAdopt(h *SGoHandle, s *SGoScope) { sgoResPlace(h, &s.res, s, nil) }

// SGoNurseryRelease releases nursery s's resources, as its exit does after the join.
func SGoNurseryRelease(s *SGoScope) int { return len(sgoResRelease(&s.res, true)) }

// SGoReleaseBody releases the current task's body resources, as its end does, and returns the
// failed releases' kinds.
func SGoReleaseBody(ok bool) (kinds []string) {
	for _, r := range sgoResRelease(&sgoCurrent().res, ok) {
		kinds = append(kinds, r.info.kind)
	}
	return kinds
}

func sgoLoopback() (ip [16]byte) {
	ip[12], ip[15] = 127, 1
	return ip
}

// SGoListen listens on 127.0.0.1:port (0: a free port) and returns the handle and its port.
func SGoListen(port int) (*SGoHandle, int, string) {
	h, e := sgoNetListen(&sgoNetGrant{ip: sgoLoopback(), port: uint16(port), addr: "127.0.0.1"})
	if e != nil {
		return nil, 0, e.kind
	}
	return h, sgoNetPort(h), ""
}
func SGoConnect(port int) (*SGoHandle, string) {
	h, e := sgoNetConnect(&sgoNetGrant{ip: sgoLoopback(), port: uint16(port), addr: "127.0.0.1"})
	return h, sgoIOErrKind(e)
}
func SGoAccept(h *SGoHandle) (*SGoHandle, string) {
	c, e := sgoNetAccept(h)
	return c, sgoIOErrKind(e)
}
func SGoConnRead(h *SGoHandle, max int) (string, string) {
	s, e := sgoConnRead(h, max)
	return s, sgoIOErrKind(e)
}
func SGoConnWrite(h *SGoHandle, s string) (int, string) {
	n, e := sgoConnWrite(h, s)
	return n, sgoIOErrKind(e)
}
func SGoNetWaiters() (n int) {
	lock(&sgoSleepLock)
	for r := sgoNetWaiters; r != nil; r = r.next {
		n++
	}
	unlock(&sgoSleepLock)
	return n
}

// SGoParseAddr parses a canonical IP:PORT as the runtime does for network grants.
func SGoParseAddr(a string) (ip [16]byte, v6 bool, port int, ok bool) {
	var g sgoNetGrant
	ok = sgoParseAddr(a, &g)
	return g.ip, g.v6, int(g.port), ok
}

// SGoFields splits as the grant parser does.
func SGoFields(s string, n int) []string { return sgoFields(s, n) }

func SGoSortStrings(s []string) { sgoSortStrings(s) }

// SGoDirList lists path in directory dir (opened as a grant directory for the call).
func SGoDirList(dir, path string) ([]string, string) {
	sgoDirGrants = append(sgoDirGrants[:0], sgoDirGrant{name: "t", fd: sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)})
	defer func() { sgoCloseFD(sgoDirGrants[0].fd); sgoDirGrants = sgoDirGrants[:0] }()
	names, e := sgoDirList(0, path)
	return names, sgoIOErrKind(e)
}

// SGoListenUnix and SGoConnectUnix use the Unix socket at path (D60).
func SGoListenUnix(path string) (*SGoHandle, string) {
	h, e := sgoNetListen(&sgoNetGrant{unix: true, path: path, addr: "unix:" + path})
	return h, sgoIOErrKind(e)
}
func SGoConnectUnix(path string) (*SGoHandle, string) {
	h, e := sgoNetConnect(&sgoNetGrant{unix: true, path: path, addr: "unix:" + path})
	return h, sgoIOErrKind(e)
}
func SGoPeerUID(h *SGoHandle) (int, string) {
	uid, e := sgoNetPeerUID(h)
	return uid, sgoIOErrKind(e)
}
func SGoPeerAddr(h *SGoHandle) (string, string) {
	addr, e := sgoNetPeerAddr(h)
	return addr, sgoIOErrKind(e)
}
func SGoFileSync(h *SGoHandle) string {
	return sgoIOErrKind(sgoFileSync(h))
}
func SGoDirRenameHook(dir, oldp, newp string, hook func(site string)) (string, bool) {
	sgoDirGrants = append(sgoDirGrants[:0], sgoDirGrant{name: "t", fd: sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)})
	sgoIORaceHook = hook
	defer func() {
		sgoIORaceHook = nil
		sgoCloseFD(sgoDirGrants[0].fd)
		sgoDirGrants = sgoDirGrants[:0]
	}()
	e := sgoDirRename(0, oldp, newp)
	if e == nil {
		return "", false
	}
	_, noEffect, _ := sgo_ioInfo(&sgoIOError{kind: e.kind, progress: e.progress})
	return e.kind, noEffect
}
func SGoDirSync(dir, path string) string {
	sgoDirGrants = append(sgoDirGrants[:0], sgoDirGrant{name: "t", fd: sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)})
	defer func() {
		sgoCloseFD(sgoDirGrants[0].fd)
		sgoDirGrants = sgoDirGrants[:0]
	}()
	return sgoIOErrKind(sgoDirSync(0, path))
}
func SGoParseEndpoint(a string) bool {
	var g sgoNetGrant
	return sgoParseEndpoint(a, &g)
}

// SGoOpenBlocking opens path read-only *without* O_NONBLOCK through the adapter's openat, so a
// FIFO without a writer blocks inside the system call (W12 R4 test hook). It returns the fd or
// the negated errno.
func SGoOpenBlocking(path string) int32 {
	return sgoOpenat(sgoAT_FDCWD, sgoCString(path), sgoO_RDONLY|sgoO_CLOEXEC, 0)
}

// SGoCloseFD closes fd.
func SGoCloseFD(fd int32) { sgoCloseFD(fd) }

// SGoDirOp runs Mkdir ("mkdir"), Remove ("remove") or Create ("create", closing the file) on
// path in directory dir opened as grant 0, with hook run in the rename windows (W12 R6; site
// "walk" between a walk's last open and its verification, "effect" before mkdirat/unlinkat). It
// returns the error kind ("" on success) and NoEffect.
func SGoDirOp(dir, op, path string, hook func(site string)) (string, bool) {
	sgoDirGrants = append(sgoDirGrants[:0], sgoDirGrant{name: "t", fd: sgoOpenat(sgoAT_FDCWD, sgoCString(dir), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)})
	sgoIORaceHook = hook
	defer func() {
		sgoIORaceHook = nil
		sgoCloseFD(sgoDirGrants[0].fd)
		sgoDirGrants = sgoDirGrants[:0]
	}()
	var e *sgoIOErr
	switch op {
	case "mkdir":
		e = sgoDirMkdir(0, path)
	case "remove":
		e = sgoDirRemove(0, path)
	case "isdir":
		e = sgoDirIsDir(0, path)
	case "open":
		var h *sgoHandle
		h, e = sgoDirOpenGrant(0, path, sgoOpenRead)
		if e == nil {
			sgoCloseFD(h.fd)
		}
	case "create":
		var h *sgoHandle
		h, e = sgoDirOpenGrant(0, path, sgoOpenCreate)
		if e == nil {
			sgoCloseFD(h.fd)
		}
	}
	if e == nil {
		return "", false
	}
	_, noEffect, _ := sgo_ioInfo(&sgoIOError{kind: e.kind, progress: e.progress})
	return e.kind, noEffect
}

// SGoHasOpenat2 reports whether resolution uses openat2 on this kernel (linux 5.6+).
func SGoHasOpenat2() bool {
	_, ok := sgoOpenBeneath(sgoAT_FDCWD, sgoCString("."), sgoO_RDONLY|sgoO_DIRECTORY|sgoO_CLOEXEC, 0)
	return ok
}

// Whole-message reads (D173): ReadLine, and the hook between two of its reads (W22 review H2).
func SGoReadLine(h *SGoHandle, max int) (string, string) {
	s, e := sgoReadLine(h, max, "File.ReadLine")
	return s, sgoIOErrKind(e)
}
func SGoSetReadLineHook(f func(h *SGoHandle)) { sgoReadLineHook = f }

// W35 (D215, D216): grant pattern matching, local addresses, and UDP PacketConn hooks.
func SGoNetSubsumes(grant, sub string) bool {
	var ng, sg sgoNetGrant
	if !sgoParseEndpoint(grant, &ng) || !sgoParseEndpoint(sub, &sg) {
		return false
	}
	return sgoNetGrantSubsumes(&ng, &sg)
}

func SGoNetMatches(grant, concrete string, listen, udp bool) bool {
	var ng, c sgoNetGrant
	ng.listen = listen
	if !sgoParseEndpoint(grant, &ng) || !sgoParseConcrete(concrete, listen, udp, !udp, listen, &c) {
		return false
	}
	return sgoNetGrantMatchesConcrete(&ng, &c)
}

func SGoListenerAddr(h *SGoHandle) (string, string) {
	a, e := sgoNetListenerAddr(h)
	return a, sgoIOErrKind(e)
}

func SGoConnLocalAddr(h *SGoHandle) (string, string) {
	a, e := sgoNetConnLocalAddr(h)
	return a, sgoIOErrKind(e)
}

func SGoListenUDP(addr string) (*SGoHandle, string, string) {
	var g sgoNetGrant
	if !sgoParseConcrete(addr, true, true, false, true, &g) {
		return nil, "", "InvalidArgument"
	}
	h, e := sgoNetListenUDP(&g)
	if e != nil {
		return nil, "", e.kind
	}
	la, le := sgoNetUDPLocalAddr(h)
	return h, la, sgoIOErrKind(le)
}

func SGoDialUDP(addr string) (*SGoHandle, string) {
	var g sgoNetGrant
	if !sgoParseConcrete(addr, false, true, false, false, &g) {
		return nil, "InvalidArgument"
	}
	h, e := sgoNetDialUDP(&g)
	return h, sgoIOErrKind(e)
}

func SGoUDPReadFrom(h *SGoHandle, limit int) (string, string, string) {
	d, p, e := sgoNetUDPReadFrom(h, limit)
	return d, p, sgoIOErrKind(e)
}

func SGoUDPWriteTo(h *SGoHandle, data, addr string) (int, string) {
	saved := sgoNetGrants
	var g4, g6 sgoNetGrant
	sgoParseEndpoint("udp:0.0.0.0/0:*", &g4)
	sgoParseEndpoint("udp:[::/0]:*", &g6)
	sgoNetGrants = []sgoNetGrant{g4, g6}
	defer func() { sgoNetGrants = saved }()
	n, e := sgoNetUDPWriteTo(h, data, addr)
	return n, sgoIOErrKind(e)
}

func SGoUDPLocalAddr(h *SGoHandle) (string, string) {
	a, e := sgoNetUDPLocalAddr(h)
	return a, sgoIOErrKind(e)
}

func SGoUDPPeerAddr(h *SGoHandle) (string, string) {
	a, e := sgoNetUDPPeerAddr(h)
	return a, sgoIOErrKind(e)
}
