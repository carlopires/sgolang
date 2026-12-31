// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

package runtime_test

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"sort"
	"strings"
	"syscall"
	"testing"
	"time"
)

// recovered runs f and returns the error it panicked with, or nil.
func recovered(f func()) (err error) {
	defer func() {
		if r := recover(); r != nil {
			err = r.(error)
		}
	}()
	f()
	return nil
}

// TestSGoHandle checks the handle rules of sgo/model/iohandle.go (I03–I05, D54–D56) on real files.
func TestSGoHandle(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "in"), []byte("hello"), 0o644); err != nil {
		t.Fatal(err)
	}
	root(t, func() {
		d := runtime.SGoDirOpen(dir, false)
		ro := runtime.SGoDirOpen(dir, true)
		if d == nil || ro == nil {
			t.Fatal("grant directory")
		}
		// Write, size, read to EOF; a read-only grant cannot create; directories are not files.
		f, k := runtime.SGoDirFile(d, "out", true)
		if k != "" {
			t.Fatalf("create: %s", k)
		}
		if n, k := runtime.SGoFileWrite(f, "abc"); n != 3 || k != "" {
			t.Fatalf("write: %d %s", n, k)
		}
		if k := runtime.SGoHandleClose(f); k != "" {
			t.Fatalf("close: %s", k)
		}
		if k := runtime.SGoHandleClose(f); k != "HandleClosed" {
			t.Fatalf("second close: %q", k)
		}
		if _, k := runtime.SGoDirFile(ro, "x", true); k != "ReadOnly" {
			t.Fatalf("create in ro grant: %q", k)
		}
		if _, k := runtime.SGoDirFile(d, ".", false); k != "IsDirectory" && k != "PathRejected" {
			t.Fatalf("open directory as file: %q", k)
		}
		in, k := runtime.SGoDirFile(ro, "in", false)
		if k != "" {
			t.Fatalf("open: %s", k)
		}
		if n, k := runtime.SGoFileSize(in); n != 5 || k != "" {
			t.Fatalf("size: %d %s", n, k)
		}
		if _, k := runtime.SGoFileWrite(in, "x"); k != "ReadOnly" {
			t.Fatalf("write to a read handle: %q", k)
		}
		var got string
		for {
			s, k := runtime.SGoFileRead(in, 2)
			if k == "EOF" {
				break
			}
			if k != "" || len(s) == 0 || len(s) > 2 {
				t.Fatalf("read: %q %s", s, k)
			}
			got += s
		}
		if got != "hello" {
			t.Fatalf("read %q", got)
		}

		// I04 (SGO-RES-002): a resource of the root's body is usable by a task inside the root's
		// nursery; a resource of one nursery is not usable by a task of another.
		s := mustOpen(t)
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			if _, k := runtime.SGoFileSize(in); k != "" {
				t.Errorf("shared use: %s", k)
			}
			return nil
		})
		mustJoin(t, s)
		s = mustOpen(t)
		scoped, _ := runtime.SGoDirFile(ro, "in", false)
		runtime.SGoAdopt(scoped, s)
		var outside error
		s2 := mustOpen(t)
		_ = s2
		mustJoin(t, s2)
		mustJoin(t, s)
		runtime.SGoNurseryRelease(s)
		s = mustOpen(t)
		other, _ := runtime.SGoDirFile(ro, "in", false)
		s3 := mustOpen(t)
		runtime.SGoAdopt(other, s3)
		mustJoin(t, s3)
		mustSpawn(t, s, func(*runtime.SGoTask) error {
			outside = recovered(func() { runtime.SGoFileSize(other) })
			return nil
		})
		mustJoin(t, s)
		if outside == nil {
			t.Error("use outside the resource's scope was allowed")
		}
		runtime.SGoNurseryRelease(s3)
		if k := runtime.SGoHandleClose(in); k != "" {
			t.Fatalf("close: %s", k)
		}

		// I05: a closed handle reaches nothing, even when its descriptor number is reused.
		again, _ := runtime.SGoDirFile(ro, "in", false)
		if _, k := runtime.SGoFileRead(in, 5); k != "HandleClosed" {
			t.Errorf("read of a closed handle: %q", k)
		}
		if s, k := runtime.SGoFileRead(again, 5); s != "hello" || k != "" {
			t.Errorf("new handle: %q %s", s, k)
		}
		runtime.SGoHandleClose(again)

		// I03 (SGO-RES-001): a resource of a nursery is released after its join, not abandoned.
		before, abandoned := runtime.SGoOpenHandles(), runtime.SGoAbandoned()
		s = mustOpen(t)
		left, _ := runtime.SGoDirFile(ro, "in", false)
		runtime.SGoAdopt(left, s)
		mustJoin(t, s)
		if n := runtime.SGoNurseryRelease(s); n != 0 {
			t.Errorf("release failed: %d", n)
		}
		if runtime.SGoOpenHandles() != before || runtime.SGoAbandoned() != abandoned {
			t.Errorf("released handle: open %d (want %d), abandoned %d", runtime.SGoOpenHandles(), before, runtime.SGoAbandoned()-abandoned)
		}
		if runtime.SGoHandleFD(left) != -1 {
			t.Error("released handle still holds a descriptor")
		}

		// D55: an operation started after cancellation observes it (the nursery body is cancelled).
		h, _ := runtime.SGoDirFile(ro, "in", false)
		s = mustOpen(t)
		runtime.SGoCancel(s)
		if _, k := runtime.SGoFileRead(h, 5); k != "Cancelled" {
			t.Errorf("read after cancellation: %q", k)
		}
		runtime.SGoJoin(s)
		if _, k := runtime.SGoFileRead(h, 5); k != "" {
			t.Errorf("read after the cancelled nursery: %q", k)
		}
		runtime.SGoHandleClose(h)
		runtime.SGoHandleClose(d)
		runtime.SGoHandleClose(ro)
	})
}

// TestSGoDirList: sorted names without "." and "..", subdirectories, many entries (several
// getdents/readdir batches), symlinks listed but not followed, and the sort itself.
func TestSGoDirList(t *testing.T) {
	dir := t.TempDir()
	var want []string
	for i := range 700 {
		n := fmt.Sprintf("f%04d-%s", (i*7919)%1000, strings.Repeat("x", i%40))
		want = append(want, n)
		if err := os.WriteFile(filepath.Join(dir, n), nil, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	os.Mkdir(filepath.Join(dir, "sub"), 0o755)
	os.WriteFile(filepath.Join(dir, "sub", "b"), nil, 0o644)
	os.WriteFile(filepath.Join(dir, "sub", "a"), nil, 0o644)
	os.Symlink("/etc", filepath.Join(dir, "link"))
	want = append(want, "sub", "link")
	sort.Strings(want)
	root(t, func() {
		got, k := runtime.SGoDirList(dir, "")
		if k != "" || !slices.Equal(got, want) {
			t.Fatalf("list: %s, %d names (want %d)", k, len(got), len(want))
		}
		if got, k := runtime.SGoDirList(dir, "sub"); k != "" || !slices.Equal(got, []string{"a", "b"}) {
			t.Errorf("sub: %q %s", got, k)
		}
		for path, kind := range map[string]string{"link": "PathRejected", "missing": "NotFound", "..": "PathRejected", "sub/a": "NotFound"} {
			if _, k := runtime.SGoDirList(dir, path); k != kind {
				t.Errorf("list %q: %q, want %q", path, k, kind)
			}
		}
	})
	s := []string{"b", "a", "c", "", "ab", "a", "z", "\xff", "0"}
	ref := slices.Clone(s)
	sort.Strings(ref)
	runtime.SGoSortStrings(s)
	if !slices.Equal(s, ref) {
		t.Errorf("sort: %q", s)
	}
}

// TestSGoBlockedOpenDoesNotStallGC: a task blocked in the adapter's openat (a FIFO with no writer)
// must not stop the world from stopping: the adapter tells the scheduler about the system call
// (entersyscall). Before W12 R4 the call held its P and the first GC waited for it forever.
func TestSGoBlockedOpenDoesNotStallGC(t *testing.T) {
	fifo := filepath.Join(t.TempDir(), "fifo")
	if err := syscall.Mkfifo(fifo, 0o600); err != nil {
		t.Skip("mkfifo:", err)
	}
	opened := make(chan int32, 1)
	go func() { opened <- runtime.SGoOpenBlocking(fifo) }()
	time.Sleep(50 * time.Millisecond) // let the open block in the kernel
	done := make(chan struct{})
	go func() {
		for i := 0; i < 20; i++ {
			runtime.GC()
		}
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(20 * time.Second):
		t.Fatal("GC did not complete while a task was blocked in the adapter's openat")
	}
	// Unblock the reader: open the FIFO for writing.
	w, err := os.OpenFile(fifo, os.O_WRONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer w.Close()
	if fd := <-opened; fd < 0 {
		t.Fatalf("blocking open failed: %d", fd)
	} else {
		runtime.SGoCloseFD(fd)
	}
}

// TestSGoRenameRaces: a directory moved out of the grant while an operation is between resolving
// and acting (W12 R6). Remove and Mkdir report the effect they had (PathRaced, NoEffect false);
// Create never truncates a file outside the grant.
func TestSGoRenameRaces(t *testing.T) {
	runtime.SGoEnterRoot()
	defer runtime.SGoLeaveRoot()
	for _, op := range []string{"remove", "mkdir"} {
		base := t.TempDir()
		grant, outside := filepath.Join(base, "grant"), filepath.Join(base, "outside")
		for _, d := range []string{filepath.Join(grant, "a", "b"), outside} {
			if err := os.MkdirAll(d, 0o755); err != nil {
				t.Fatal(err)
			}
		}
		if err := os.WriteFile(filepath.Join(grant, "a", "b", "x"), nil, 0o644); err != nil {
			t.Fatal(err)
		}
		target := "a/b/x"
		if op == "mkdir" {
			target = "a/b/y"
		}
		moved := false
		kind, noEffect := runtime.SGoDirOp(grant, op, target, func(site string) {
			if site == "effect" && !moved {
				moved = true
				if err := os.Rename(filepath.Join(grant, "a"), filepath.Join(outside, "a")); err != nil {
					t.Error(err)
				}
			}
		})
		if kind != "PathRaced" || noEffect {
			t.Errorf("%s with the parent moved out: kind %q, NoEffect %v; want PathRaced, false", op, kind, noEffect)
		}
	}

	base := t.TempDir()
	grant, outside := filepath.Join(base, "grant"), filepath.Join(base, "outside")
	for _, d := range []string{filepath.Join(grant, "a"), outside} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	precious := filepath.Join(grant, "a", "f")
	if err := os.WriteFile(precious, []byte("precious"), 0o644); err != nil {
		t.Fatal(err)
	}
	moved := false
	kind, _ := runtime.SGoDirOp(grant, "create", "a/f", func(site string) {
		if site == "walk" && !moved {
			moved = true
			if err := os.Rename(filepath.Join(grant, "a"), filepath.Join(outside, "a")); err != nil {
				t.Error(err)
			}
		}
	})
	if data, err := os.ReadFile(filepath.Join(outside, "a", "f")); moved && (err != nil || string(data) != "precious") {
		t.Errorf("Create through a raced path changed the file outside the grant: %q, %v (kind %q)", data, err, kind)
	}
	// The verification fails and the retry finds a/ gone from the grant: NotFound (or
	// PathRejected if renames kept racing). Either way nothing inside the grant was created.
	if moved && kind != "NotFound" && kind != "PathRejected" {
		t.Errorf("Create through a raced path: kind %q, want NotFound or PathRejected", kind)
	}
	if !moved && !runtime.SGoHasOpenat2() {
		t.Error("the walk's race window was never reached")
	}
}

// TestSGoCreateRaceReported: in walk mode, a Create whose parent another process moves out of the
// grant while it resolves reports the file it created there as PathRaced (an effect happened:
// NoEffect false), and leaves an existing file untouched with NoEffect true (W12 R11).
func TestSGoCreateRaceReported(t *testing.T) {
	runtime.SGoEnterRoot()
	defer runtime.SGoLeaveRoot()
	runtime.SGoForceWalk(true)
	defer runtime.SGoForceWalk(false)
	for _, existing := range []bool{false, true} {
		base := t.TempDir()
		grant, outside := filepath.Join(base, "grant"), filepath.Join(base, "outside")
		for _, d := range []string{filepath.Join(grant, "a"), outside} {
			if err := os.MkdirAll(d, 0o755); err != nil {
				t.Fatal(err)
			}
		}
		if existing {
			if err := os.WriteFile(filepath.Join(grant, "a", "f"), []byte("precious"), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		moved := false
		kind, noEffect := runtime.SGoDirOp(grant, "create", "a/f", func(site string) {
			if site == "walk" && !moved {
				moved = true
				if err := os.Rename(filepath.Join(grant, "a"), filepath.Join(outside, "a")); err != nil {
					t.Error(err)
				}
			}
		})
		if !moved {
			t.Fatal("the walk's race window was never reached")
		}
		data, err := os.ReadFile(filepath.Join(outside, "a", "f"))
		switch {
		case err != nil:
			t.Errorf("existing=%v: %v", existing, err)
		case existing && (string(data) != "precious" || kind == "PathRaced" || !noEffect):
			t.Errorf("existing file: %q, kind %q, NoEffect %v; want it unchanged with no effect reported", data, kind, noEffect)
		case !existing && (len(data) != 0 || kind != "PathRaced" || noEffect):
			t.Errorf("created file: %q, kind %q, NoEffect %v; want an empty file reported as PathRaced, NoEffect false", data, kind, noEffect)
		}
	}
}

// TestSGoReadLineClose: a Close between two reads of one ReadLine (the read turn held, no
// operation in progress) is ResourceBusy, and the ReadLine returns its line (W22 review H2).
func TestSGoReadLineClose(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "in"), []byte("abc"), 0o644); err != nil {
		t.Fatal(err)
	}
	root(t, func() {
		d := runtime.SGoDirOpen(dir, true)
		f, k := runtime.SGoDirFile(d, "in", false)
		if k != "" {
			t.Fatalf("open: %s", k)
		}
		var closed []string
		runtime.SGoSetReadLineHook(func(h *runtime.SGoHandle) { closed = append(closed, runtime.SGoHandleClose(h)) })
		line, k := runtime.SGoReadLine(f, 10) // "abc", then end of file: two reads
		runtime.SGoSetReadLineHook(nil)
		if len(closed) != 1 || closed[0] != "ResourceBusy" {
			t.Fatalf("Close between the reads of ReadLine: %q, want [ResourceBusy]", closed)
		}
		if line != "abc" || k != "" {
			t.Fatalf("ReadLine: %q %q", line, k)
		}
		if k := runtime.SGoHandleClose(f); k != "" {
			t.Fatalf("Close after ReadLine: %q", k)
		}
	})
}

// TestSGoDirRenameAndSync: Dir.Rename, Dir.Sync, File.Sync, and Rename race detection (D205).
func TestSGoDirRenameAndSync(t *testing.T) {
	root(t, func() {
		dir := t.TempDir()
		d := runtime.SGoDirOpen(dir, false)
		f, k := runtime.SGoDirFile(d, "tmp", true)
		if k != "" {
			t.Fatalf("create: %s", k)
		}
		if _, k := runtime.SGoFileWrite(f, "durable"); k != "" {
			t.Fatalf("write: %s", k)
		}
		if k := runtime.SGoFileSync(f); k != "" {
			t.Fatalf("file sync: %s", k)
		}
		if k := runtime.SGoHandleClose(f); k != "" {
			t.Fatalf("close: %s", k)
		}
		if k, _ := runtime.SGoDirRenameHook(dir, "tmp", "final", nil); k != "" {
			t.Fatalf("rename: %s", k)
		}
		if k := runtime.SGoDirSync(dir, ""); k != "" {
			t.Fatalf("dir sync: %s", k)
		}
		if data, err := os.ReadFile(filepath.Join(dir, "final")); err != nil || string(data) != "durable" {
			t.Fatalf("after rename: %q %v", data, err)
		}
		runtime.SGoHandleClose(d)

		// Race: parent moved outside grant before renameat -> PathRaced with NoEffect false.
		base := t.TempDir()
		grant, outside := filepath.Join(base, "grant"), filepath.Join(base, "outside")
		for _, p := range []string{filepath.Join(grant, "a", "b"), outside} {
			if err := os.MkdirAll(p, 0o755); err != nil {
				t.Fatal(err)
			}
		}
		if err := os.WriteFile(filepath.Join(grant, "a", "b", "src"), []byte("x"), 0o644); err != nil {
			t.Fatal(err)
		}
		moved := false
		kind, noEffect := runtime.SGoDirRenameHook(grant, "a/b/src", "a/b/dst", func(site string) {
			if site == "effect" && !moved {
				moved = true
				if err := os.Rename(filepath.Join(grant, "a"), filepath.Join(outside, "a")); err != nil {
					t.Error(err)
				}
			}
		})
		if kind != "PathRaced" || noEffect {
			t.Errorf("rename with parent moved out: kind %q, NoEffect %v; want PathRaced, false", kind, noEffect)
		}
	})
}

// TestSGoRandomAccessAndFileLock verifies Dir.OpenRW, File.ReadAt, File.WriteAt, File.Truncate,
// and Dir.Lock (non-blocking exclusive flock + release on close/scope exit, D227).
func TestSGoRandomAccessAndFileLock(t *testing.T) {
	root(t, func() {
		dir := t.TempDir()
		d := runtime.SGoDirOpen(dir, false)
		ro := runtime.SGoDirOpen(dir, true)
		defer runtime.SGoHandleClose(d)
		defer runtime.SGoHandleClose(ro)

		// Read-only directory refuses OpenRW and Lock.
		if _, k := runtime.SGoDirOpenRW(ro, "db"); k != "ReadOnly" {
			t.Fatalf("OpenRW on ro: %q", k)
		}
		if _, k := runtime.SGoDirLock(ro, "LOCK"); k != "ReadOnly" {
			t.Fatalf("Lock on ro: %q", k)
		}

		// OpenRW creates without truncating on reopen; WriteAt/ReadAt/Truncate work.
		f, k := runtime.SGoDirOpenRW(d, "db")
		if k != "" {
			t.Fatalf("OpenRW create: %s", k)
		}
		if n, k := runtime.SGoFileWriteAt(f, 0, "hello world!"); n != 12 || k != "" {
			t.Fatalf("WriteAt 0: %d %s", n, k)
		}
		if n, k := runtime.SGoFileWriteAt(f, 6, "S-Go!"); n != 5 || k != "" {
			t.Fatalf("WriteAt 6: %d %s", n, k)
		}
		if s, k := runtime.SGoFileReadAt(f, 0, 12); s != "hello S-Go!!" || k != "" {
			t.Fatalf("ReadAt 0..12: %q %s", s, k)
		}
		// Partial tail read succeeds; past-EOF returns EOF; negative args return InvalidArgument.
		if s, k := runtime.SGoFileReadAt(f, 9, 100); s != "o!!" || k != "" {
			t.Fatalf("ReadAt tail: %q %s", s, k)
		}
		if _, k := runtime.SGoFileReadAt(f, 12, 4); k != "EOF" {
			t.Fatalf("ReadAt EOF: %q", k)
		}
		if _, k := runtime.SGoFileReadAt(f, -1, 4); k != "InvalidArgument" {
			t.Fatalf("ReadAt neg off: %q", k)
		}
		if _, k := runtime.SGoFileWriteAt(f, -1, "x"); k != "InvalidArgument" {
			t.Fatalf("WriteAt neg off: %q", k)
		}
		if k := runtime.SGoFileTruncate(f, -1); k != "InvalidArgument" {
			t.Fatalf("Truncate neg: %q", k)
		}
		if k := runtime.SGoFileTruncate(f, 10); k != "" {
			t.Fatalf("Truncate 10: %s", k)
		}
		if sz, k := runtime.SGoFileSize(f); sz != 10 || k != "" {
			t.Fatalf("Size after truncate: %d %s", sz, k)
		}
		// Sparse WriteAt beyond EOF zero-fills gap.
		if _, k := runtime.SGoFileWriteAt(f, 12, "Z"); k != "" {
			t.Fatalf("WriteAt sparse: %s", k)
		}
		if s, k := runtime.SGoFileReadAt(f, 9, 4); s != "o\x00\x00Z" || k != "" {
			t.Fatalf("ReadAt sparse: %q %s", s, k)
		}
		runtime.SGoHandleClose(f)

		// Reopening with OpenRW preserves existing contents (does not truncate).
		f2, k := runtime.SGoDirOpenRW(d, "db")
		if k != "" {
			t.Fatalf("OpenRW reopen: %s", k)
		}
		if s, k := runtime.SGoFileReadAt(f2, 0, 10); s != "hello S-Go" || k != "" {
			t.Fatalf("OpenRW preserved: %q %s", s, k)
		}
		runtime.SGoHandleClose(f2)

		// Read-only file handle allows ReadAt, refuses WriteAt and Truncate.
		rf, k := runtime.SGoDirFile(ro, "db", false)
		if k != "" {
			t.Fatalf("open ro file: %s", k)
		}
		if s, k := runtime.SGoFileReadAt(rf, 0, 5); s != "hello" || k != "" {
			t.Fatalf("ReadAt ro: %q %s", s, k)
		}
		if _, k := runtime.SGoFileWriteAt(rf, 0, "x"); k != "ReadOnly" {
			t.Fatalf("WriteAt ro: %q", k)
		}
		if k := runtime.SGoFileTruncate(rf, 1); k != "ReadOnly" {
			t.Fatalf("Truncate ro: %q", k)
		}
		runtime.SGoHandleClose(rf)

		// Exclusive Dir.Lock: second Lock fails with Locked until first is closed.
		lk1, k := runtime.SGoDirLock(d, "LOCK")
		if k != "" {
			t.Fatalf("Lock 1: %s", k)
		}
		if _, k := runtime.SGoDirLock(d, "LOCK"); k != "Locked" {
			t.Fatalf("Lock 2 while held: %q, want Locked", k)
		}
		if k := runtime.SGoHandleClose(lk1); k != "" {
			t.Fatalf("Lock 1 close: %s", k)
		}
		lk2, k := runtime.SGoDirLock(d, "LOCK")
		if k != "" {
			t.Fatalf("Lock 2 after release: %s", k)
		}
		runtime.SGoHandleClose(lk2)
	})
}

// TestSGoStat verifies Dir.Stat and File.Stat size, IsDir, exact ModTimeNs agreement with
// os.Stat, symlink rejection (PathRejected), and missing-file NotFound (D231).
func TestSGoStat(t *testing.T) {
	root(t, func() {
		dir := t.TempDir()
		sub := filepath.Join(dir, "sub")
		if err := os.Mkdir(sub, 0o755); err != nil {
			t.Fatal(err)
		}
		filePath := filepath.Join(sub, "blob.bin")
		if err := os.WriteFile(filePath, []byte("hello blake3!"), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(filePath, filepath.Join(dir, "link")); err != nil {
			t.Fatal(err)
		}
		wantInfo, err := os.Stat(filePath)
		if err != nil {
			t.Fatal(err)
		}
		wantDirInfo, err := os.Stat(sub)
		if err != nil {
			t.Fatal(err)
		}

		// Dir.Stat on regular file matches os.Stat size and exact nanosecond mtime.
		sz, mt, isDir, k := runtime.SGoDirStat(dir, "sub/blob.bin")
		if k != "" || isDir || sz != 13 || int64(mt) != wantInfo.ModTime().UnixNano() {
			t.Fatalf("Dir.Stat file: sz=%d mt=%d isDir=%v k=%q (want sz=13 mt=%d)", sz, mt, isDir, k, wantInfo.ModTime().UnixNano())
		}

		// Dir.Stat on subdirectory and "" (self).
		sz, mt, isDir, k = runtime.SGoDirStat(dir, "sub")
		if k != "" || !isDir || sz != 0 || int64(mt) != wantDirInfo.ModTime().UnixNano() {
			t.Fatalf("Dir.Stat sub: sz=%d mt=%d isDir=%v k=%q (want mt=%d)", sz, mt, isDir, k, wantDirInfo.ModTime().UnixNano())
		}
		sz, mt, isDir, k = runtime.SGoDirStat(dir, "")
		if k != "" || !isDir || sz != 0 || mt <= 0 {
			t.Fatalf("Dir.Stat self: sz=%d mt=%d isDir=%v k=%q", sz, mt, isDir, k)
		}

		// Symlink -> PathRejected; missing -> NotFound.
		if _, _, _, k = runtime.SGoDirStat(dir, "link"); k != "PathRejected" {
			t.Fatalf("Dir.Stat symlink: %q, want PathRejected", k)
		}
		if _, _, _, k = runtime.SGoDirStat(dir, "missing"); k != "NotFound" {
			t.Fatalf("Dir.Stat missing: %q, want NotFound", k)
		}

		// File.Stat matches Dir.Stat on open handle.
		d := runtime.SGoDirOpen(dir, true)
		defer runtime.SGoHandleClose(d)
		f, k := runtime.SGoDirFile(d, "sub/blob.bin", false)
		if k != "" {
			t.Fatalf("open file: %s", k)
		}
		sz, mt, isDir, k = runtime.SGoFileStat(f)
		if k != "" || isDir || sz != 13 || int64(mt) != wantInfo.ModTime().UnixNano() {
			t.Fatalf("File.Stat: sz=%d mt=%d isDir=%v k=%q", sz, mt, isDir, k)
		}
		runtime.SGoHandleClose(f)
	})
}
