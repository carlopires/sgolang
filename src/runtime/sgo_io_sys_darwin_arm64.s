// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// libc trampolines of the S-Go file adapters (sgo_io_sys_darwin.go). Each returns the result, or
// the negated errno when libc returns -1.

#include "go_asm.h"
#include "textflag.h"

// openat(dirfd int32 @0, path @8, flags int32 @16, mode int32 @20); mode is variadic: on the stack.
TEXT runtime·sgo_openat_trampoline(SB),NOSPLIT,$0
	SUB	$16, RSP
	MOVW	20(R0), R3
	MOVW	R3, (RSP)
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_openat(SB)
	ADD	$16, RSP
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// fstatat(dirfd int32 @0, path @8, st @16, flags int32 @24)
TEXT runtime·sgo_fstatat_trampoline(SB),NOSPLIT,$0
	MOVW	24(R0), R3
	MOVD	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_fstatat(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// fstat(fd int32 @0, st @8)
TEXT runtime·sgo_fstat_trampoline(SB),NOSPLIT,$0
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_fstat(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// mkdirat(dirfd int32 @0, path @8, mode int32 @16)
TEXT runtime·sgo_mkdirat_trampoline(SB),NOSPLIT,$0
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_mkdirat(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// unlinkat(dirfd int32 @0, path @8, flags int32 @16)
TEXT runtime·sgo_unlinkat_trampoline(SB),NOSPLIT,$0
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_unlinkat(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// renameat(oldfd int32 @0, oldpath @8, newfd int32 @16, newpath @24)
TEXT runtime·sgo_renameat_trampoline(SB),NOSPLIT,$0
	MOVD	24(R0), R3
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_renameat(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// fsync(fd int32 @0)
TEXT runtime·sgo_fsync_trampoline(SB),NOSPLIT,$0
	MOVW	0(R0), R0
	BL	libc_fsync(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// Socket functions, called through syscallN_trampoline (sgo_net_sys_darwin.go).
TEXT runtime·sgo_socket_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_socket(SB)
TEXT runtime·sgo_connect_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_connect(SB)
TEXT runtime·sgo_bind_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_bind(SB)
TEXT runtime·sgo_listen_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_listen(SB)
TEXT runtime·sgo_accept_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_accept(SB)
TEXT runtime·sgo_setsockopt_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_setsockopt(SB)
TEXT runtime·sgo_getsockopt_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_getsockopt(SB)
TEXT runtime·sgo_getsockname_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_getsockname(SB)
TEXT runtime·sgo_getpeername_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_getpeername(SB)
TEXT runtime·sgo_sendto_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_sendto(SB)
TEXT runtime·sgo_recvfrom_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_recvfrom(SB)
TEXT runtime·sgo_fdopendir_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_fdopendir(SB)
TEXT runtime·sgo_readdir_r_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_readdir_r(SB)
TEXT runtime·sgo_closedir_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_closedir(SB)
TEXT runtime·sgo_getpeereid_trampoline(SB),NOSPLIT,$0-0
	JMP	libc_getpeereid(SB)

// ftruncate(fd int32 @0, size int64 @8). The scheduler is told by the Go caller (entersyscall).
TEXT runtime·sgo_ftruncate_trampoline(SB),NOSPLIT,$0
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_ftruncate(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// pread(fd int32 @0, p @8, n int32 @16, off int64 @24)
TEXT runtime·sgo_pread_trampoline(SB),NOSPLIT,$0
	MOVD	24(R0), R3
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_pread(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// pwrite(fd int32 @0, p @8, n int32 @16, off int64 @24)
TEXT runtime·sgo_pwrite_trampoline(SB),NOSPLIT,$0
	MOVD	24(R0), R3
	MOVW	16(R0), R2
	MOVD	8(R0), R1
	MOVW	0(R0), R0
	BL	libc_pwrite(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// flock(fd int32 @0, op int32 @4)
TEXT runtime·sgo_flock_trampoline(SB),NOSPLIT,$0
	MOVW	4(R0), R1
	MOVW	0(R0), R0
	BL	libc_flock(SB)
	MOVD	$-1, R1
	CMP	R0, R1
	BNE	noerr
	BL	libc_error(SB)
	MOVW	(R0), R0
	NEG	R0, R0
noerr:
	RET

// ioctl(fd int32 @0, req @8, arg @16) -> ret int32 @24. The third argument is variadic and is
// passed on the stack (as fcntl_trampoline, sys_darwin_arm64.s).
TEXT runtime·sgo_ioctl_trampoline(SB),NOSPLIT,$0
	SUB	$16, RSP
	MOVD	R0, R19
	MOVW	0(R19), R0
	MOVD	8(R19), R1
	MOVD	16(R19), R2
	MOVD	R2, (RSP)
	BL	libc_ioctl(SB)
	MOVW	R0, 24(R19)
	ADD	$16, RSP
	RET
