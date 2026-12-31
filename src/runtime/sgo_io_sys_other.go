// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

//go:build !(linux && (amd64 || arm64)) && !(darwin && arm64)

// The S-Go file adapters exist only on the S-Go targets (darwin/arm64, linux/amd64,
// linux/arm64); elsewhere every call fails with ENOSYS.

package runtime

import "unsafe"

const (
	sgoO_RDONLY, sgoO_WRONLY, sgoO_RDWR, sgoO_CREAT, sgoO_EXCL, sgoO_TRUNC, sgoO_CLOEXEC = 0, 1, 2, 0, 0, 0, 0
	sgoLOCK_EX, sgoLOCK_NB                                                               = 2, 4
	sgoO_NOFOLLOW, sgoO_DIRECTORY                                                 = 0, 0
	sgoAT_SYMLINK_NOFOLLOW, sgoAT_REMOVEDIR                                       = 0, 0
	sgoENOENT, sgoEINTR, sgoEEXIST, sgoENOTDIR, sgoEISDIR, sgoELOOP, sgoENOTEMPTY = 2, 4, 17, 20, 21, 40, 39
	sgoAT_FDCWD                                                                   = -100
	sgoENOSYS                                                                     = 38
	sgoO_NONBLOCK, sgoENXIO                                                       = 0, 6
)

type sgoStatBuf [256]byte

func sgoStatID(b *sgoStatBuf) (dev, ino uint64, isDir, isLink bool)           { return }
func sgoOpenat(dirfd int32, path *byte, flags, mode int32) int32              { return -sgoENOSYS }
func sgoFstatat(dirfd int32, path *byte, st *sgoStatBuf, flags int32) int32   { return -sgoENOSYS }
func sgoFstat(fd int32, st *sgoStatBuf) int32                                 { return -sgoENOSYS }
func sgoMkdirat(dirfd int32, path *byte, mode int32) int32                    { return -sgoENOSYS }
func sgoUnlinkat(dirfd int32, path *byte, flags int32) int32                  { return -sgoENOSYS }
func sgoCloseFD(fd int32) int32                                               { return 0 }
func sgoFtruncate(fd int32, size int64) int32                          { return -sgoENOSYS }
func sgoPread(fd int32, p unsafe.Pointer, n int32, off int64) int32    { return -sgoENOSYS }
func sgoPwrite(fd int32, p unsafe.Pointer, n int32, off int64) int32   { return -sgoENOSYS }
func sgoFlock(fd int32, op int32) int32                                { return -sgoENOSYS }
func sgoRenameat(oldfd int32, oldpath *byte, newfd int32, newpath *byte) int32 { return -sgoENOSYS }
func sgoFsync(fd int32) int32                                                  { return -sgoENOSYS }
func sgoOpenBeneath(dirfd int32, path *byte, flags, mode int32) (int32, bool) { return 0, false }

const sgoEAGAIN_RESOLVE, sgoEXDEV = -1, 18

func sgoClearNonblock(fd int32) {}

func sgoStatSize(b *sgoStatBuf) int64    { return 0 }
func sgoStatMtimeNs(b *sgoStatBuf) int64 { return 0 }

const (
	sgoAF_INET, sgoAF_INET6                                           = 2, 10
	sgoEAGAIN, sgoEINPROGRESS, sgoEPIPE, sgoEADDRINUSE, sgoECONNRESET = -1, -2, -3, -4, -5
	sgoECONNREFUSED, sgoENETUNREACH, sgoEHOSTUNREACH, sgoETIMEDOUT    = -6, -7, -8, -9
	sgoSOL_SOCKET, sgoSO_ERROR, sgoSO_REUSEADDR                       = 0, 0, 0
	sgoIPPROTO_IPV6, sgoIPV6_V6ONLY                                   = 41, 26
)

func sgoSockaddr(b *sgoSockaddrBuf, g *sgoNetGrant) uintptr { return 0 }
func sgoSocket(g *sgoNetGrant) int32                        { return -sgoENOSYS }
func sgoSocketType(g *sgoNetGrant, typ uintptr) int32       { return -sgoENOSYS }

const sgoSOCK_DGRAM = 2

func sgoConnectSys(fd int32, sa *sgoSockaddrBuf, n uintptr) int32            { return -sgoENOSYS }
func sgoBind(fd int32, sa *sgoSockaddrBuf, n uintptr) int32                  { return -sgoENOSYS }
func sgoListenSys(fd int32, backlog int32) int32                             { return -sgoENOSYS }
func sgoAccept(fd int32) int32                                               { return -sgoENOSYS }
func sgoSetsockoptInt(fd, level, name, v int32) int32                        { return -sgoENOSYS }
func sgoGetsockoptInt(fd, level, name int32) (int32, int32)                  { return 0, -sgoENOSYS }
func sgoLocalPort(fd int32) (uint16, int32)                                  { return 0, -sgoENOSYS }
func sgoLocalAddr(fd int32) (sgoNetGrant, uint16, int32)                     { return sgoNetGrant{}, 0, -sgoENOSYS }
func sgoPeerAddr(fd int32) (sgoNetGrant, uint16, int32)                      { return sgoNetGrant{}, 0, -sgoENOSYS }
func sgoRecvFrom(fd int32, buf unsafe.Pointer, n int32) (int32, sgoNetGrant, uint16) {
	return -sgoENOSYS, sgoNetGrant{}, 0
}
func sgoSendTo(fd int32, buf unsafe.Pointer, n int32, sa *sgoSockaddrBuf, saLen uintptr) int32 {
	return -sgoENOSYS
}

func sgoReadDirNames(fd int32) ([]string, int32) { return nil, -sgoENOSYS }

func sgoPeerUID(fd int32) (int, int32) { return 0, -sgoENOSYS }
func sgoStatMode(b *sgoStatBuf) uint32 { return 0 }

const (
	sgoTIOCGETA   = 0
	sgoTIOCGWINSZ = 0
)

// sgoIoctl is not provided on this platform: no stream is a terminal.
func sgoIoctl(fd int32, req uintptr, arg unsafe.Pointer) int32 { return -1 }

const (
	sgoTIOCSETA    = 0
	sgoTermiosSize = 64
)

func sgoTermiosClearEcho(t *[sgoTermiosSize]byte) {}
