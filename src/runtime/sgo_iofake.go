// Copyright 2026 The S-Go Authors. All rights reserved.
// Use of this source code is governed by a BSD-style
// license that can be found in the LICENSE file.

// Lab fake of the file adapters (W09 step 4, D58): an in-memory directory tree per grant, empty
// at the start of the run, with the contracts and errors of the real adapters (sgo_iodir.go,
// sgo_io.go). Every operation is a choice point (SGO-LAB-003). Lab runs are serialized by the
// baton, so the tree needs no lock. Real host I/O is never reached from a lab binary.

package runtime

type sgoFakeNode struct {
	dir       bool
	locked    bool
	modTimeNs int64
	data      []byte
	kids      []sgoFakeEntry // directories: entries in creation order
}

func sgoLabNowNs() int64 {
	if sgoLab == nil {
		return 0
	}
	return (sgoLab.epoch + sgoLab.now) * 1_000_000
}

type sgoFakeEntry struct {
	name string
	node *sgoFakeNode
}

// sgoFakeFile is the open-file state of a fake file handle.
type sgoFakeFile struct {
	node *sgoFakeNode
	off  int
}

func (d *sgoFakeNode) lookup(name string) *sgoFakeNode {
	for _, e := range d.kids {
		if e.name == name {
			return e.node
		}
	}
	return nil
}

// sgoFakeWalk resolves path in grant g: the parent directory, the last name, and the node it
// names (nil if none). path "" names the grant's root itself (parent nil).
func sgoFakeWalk(g int, path string) (parent *sgoFakeNode, last string, node *sgoFakeNode, e *sgoIOErr) {
	sgoLabPoint()
	if sgoTaskCancellation(sgoCurrent()) != nil {
		return nil, "", nil, &sgoIOErr{kind: "Cancelled"}
	}
	return sgoFakeWalkRaw(g, path)
}

func sgoFakeWalkRaw(g int, path string) (parent *sgoFakeNode, last string, node *sgoFakeNode, e *sgoIOErr) {
	root := sgoDirGrants[g].fake
	if path == "" {
		return nil, "", root, nil
	}
	names, ok := sgoParsePath(path)
	if !ok {
		return nil, "", nil, &sgoIOErr{kind: "PathRejected"}
	}
	d := root
	for _, n := range names[:len(names)-1] {
		d = d.lookup(n)
		if d == nil || !d.dir {
			return nil, "", nil, &sgoIOErr{kind: "NotFound"}
		}
	}
	last = names[len(names)-1]
	return d, last, d.lookup(last), nil
}

func sgoFakeIsDir(g int, path string) *sgoIOErr {
	p, _, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return e
	case p == nil:
		return &sgoIOErr{kind: "PathRejected"} // "" is a path only for List, as in sgoResolve
	case n == nil || !n.dir:
		return &sgoIOErr{kind: "NotFound"}
	}
	return nil
}

func sgoFakeStat(g int, path string) (int, int, bool, *sgoIOErr) {
	_, _, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return 0, 0, false, e
	case n == nil:
		return 0, 0, false, &sgoIOErr{kind: "NotFound"}
	}
	sz := 0
	if !n.dir {
		sz = len(n.data)
	}
	return sz, int(n.modTimeNs), n.dir, nil
}

func sgoFakeMkdir(g int, path string) *sgoIOErr {
	p, last, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return e
	case p == nil:
		return &sgoIOErr{kind: "PathRejected"}
	case n != nil:
		return &sgoIOErr{kind: "Exists"}
	}
	now := sgoLabNowNs()
	p.modTimeNs = now
	p.kids = append(p.kids, sgoFakeEntry{last, &sgoFakeNode{dir: true, modTimeNs: now}})
	return nil
}

func sgoFakeRemove(g int, path string) *sgoIOErr {
	p, _, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return e
	case p == nil:
		return &sgoIOErr{kind: "PathRejected"}
	case n == nil:
		return &sgoIOErr{kind: "NotFound"}
	case n.dir && len(n.kids) > 0:
		return &sgoIOErr{kind: "NotEmpty"}
	}
	for i, k := range p.kids {
		if k.node == n {
			p.kids = append(p.kids[:i:i], p.kids[i+1:]...)
			break
		}
	}
	return nil
}

func sgoFakeHasNode(root, target *sgoFakeNode) bool {
	if root == target {
		return true
	}
	for _, k := range root.kids {
		if k.node.dir && sgoFakeHasNode(k.node, target) {
			return true
		}
	}
	return false
}

func sgoFakeRename(g int, oldpath, newpath string) *sgoIOErr {
	if sgoDirGrants[g].ro {
		return &sgoIOErr{kind: "ReadOnly"}
	}
	op, _, on, e := sgoFakeWalk(g, oldpath)
	if e != nil {
		return e
	}
	if op == nil {
		return &sgoIOErr{kind: "PathRejected"}
	}
	if on == nil {
		return &sgoIOErr{kind: "NotFound"}
	}
	np, nlast, nn, e := sgoFakeWalkRaw(g, newpath)
	if e != nil {
		return e
	}
	if np == nil {
		return &sgoIOErr{kind: "PathRejected"}
	}
	if on == nn {
		return nil
	}
	if on.dir && sgoFakeHasNode(on, np) {
		return &sgoIOErr{kind: "PathRejected"}
	}
	if nn != nil {
		switch {
		case on.dir && !nn.dir:
			return &sgoIOErr{kind: "NotFound"}
		case !on.dir && nn.dir:
			return &sgoIOErr{kind: "IsDirectory"}
		case on.dir && nn.dir && len(nn.kids) > 0:
			return &sgoIOErr{kind: "NotEmpty"}
		}
		for i, k := range np.kids {
			if k.node == nn {
				np.kids = append(np.kids[:i:i], np.kids[i+1:]...)
				break
			}
		}
	}
	for i, k := range op.kids {
		if k.node == on {
			op.kids = append(op.kids[:i:i], op.kids[i+1:]...)
			break
		}
	}
	np.kids = append(np.kids, sgoFakeEntry{nlast, on})
	return nil
}

func sgoFakeDirSync(g int, path string) *sgoIOErr {
	_, _, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return e
	case n == nil || !n.dir:
		return &sgoIOErr{kind: "NotFound"}
	}
	return nil
}

func sgoFakeList(g int, path string) ([]string, *sgoIOErr) {
	_, _, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return nil, e
	case n == nil || !n.dir:
		return nil, &sgoIOErr{kind: "NotFound"}
	}
	names := make([]string, len(n.kids))
	for i, k := range n.kids {
		names[i] = k.name
	}
	sgoSortStrings(names)
	return names, nil
}

// sgoFakeOpen opens path in grant g as a fake file handle of the calling task.
func sgoFakeOpen(g int, path string, mode int) (*sgoHandle, *sgoIOErr) {
	if mode != sgoOpenRead && sgoDirGrants[g].ro {
		return nil, &sgoIOErr{kind: "ReadOnly"}
	}
	p, last, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return nil, e
	case p == nil:
		return nil, &sgoIOErr{kind: "PathRejected"}
	case n != nil && n.dir:
		return nil, &sgoIOErr{kind: "IsDirectory"}
	case n == nil && mode == sgoOpenRead:
		return nil, &sgoIOErr{kind: "NotFound"}
	case n == nil:
		now := sgoLabNowNs()
		n = &sgoFakeNode{modTimeNs: now}
		p.modTimeNs = now
		p.kids = append(p.kids, sgoFakeEntry{last, n})
	case mode == sgoOpenCreate:
		n.data = nil // truncate
		n.modTimeNs = sgoLabNowNs()
	}
	h := sgoHandleNew(sgoHFile, -1, path)
	h.read = mode != sgoOpenCreate
	h.write = mode != sgoOpenRead
	h.fake = &sgoFakeFile{node: n}
	return h, nil
}

func sgoFakeLock(g int, path string) (*sgoHandle, *sgoIOErr) {
	if sgoDirGrants[g].ro {
		return nil, &sgoIOErr{kind: "ReadOnly"}
	}
	p, last, n, e := sgoFakeWalk(g, path)
	switch {
	case e != nil:
		return nil, e
	case p == nil:
		return nil, &sgoIOErr{kind: "PathRejected"}
	case n != nil && n.dir:
		return nil, &sgoIOErr{kind: "IsDirectory"}
	case n == nil:
		n = &sgoFakeNode{}
		p.kids = append(p.kids, sgoFakeEntry{last, n})
	}
	if n.locked {
		return nil, &sgoIOErr{kind: "Locked"}
	}
	n.locked = true
	h := sgoHandleNew(sgoHFileLock, -1, path)
	h.fake = &sgoFakeFile{node: n}
	return h, nil
}

func sgoFakeRead(h *sgoHandle, max int) (string, *sgoIOErr) {
	sgoLabPoint()
	f := h.fake
	if f.off >= len(f.node.data) {
		return "", &sgoIOErr{kind: "EOF"}
	}
	end := min(len(f.node.data), f.off+min(max, sgoIOChunk))
	s := string(f.node.data[f.off:end])
	f.off = end
	return s, nil
}

func sgoFakeReadAt(h *sgoHandle, off, limit int) (string, *sgoIOErr) {
	f := h.fake
	if off >= len(f.node.data) {
		sgoLabPoint()
		return "", &sgoIOErr{kind: "EOF"}
	}
	avail := min(limit, len(f.node.data)-off)
	var out []byte
	done := 0
	for done < avail {
		sgoLabPoint()
		if done > 0 && sgoTaskCancellation(sgoCurrent()) != nil {
			return string(out), &sgoIOErr{"Cancelled", done}
		}
		chunk := min(avail-done, sgoIOChunk)
		if done == 0 && chunk == avail {
			return string(f.node.data[off : off+chunk]), nil
		}
		out = append(out, f.node.data[off+done:off+done+chunk]...)
		done += chunk
	}
	return string(out), nil
}

func sgoFakeWrite(h *sgoHandle, s string) (int, *sgoIOErr) {
	f := h.fake
	done := 0
	for done < len(s) {
		sgoLabPoint() // each bounded call is a choice point; cancellation is seen between calls
		if done > 0 && sgoTaskCancellation(sgoCurrent()) != nil {
			return done, &sgoIOErr{"Cancelled", done}
		}
		chunk := s[done : done+min(len(s)-done, sgoIOChunk)]
		if f.off > len(f.node.data) {
			f.node.data = append(f.node.data, make([]byte, f.off-len(f.node.data))...)
		}
		n := copy(f.node.data[f.off:], chunk)
		f.node.data = append(f.node.data, chunk[n:]...)
		f.node.modTimeNs = sgoLabNowNs()
		f.off += len(chunk)
		done += len(chunk)
	}
	return done, nil
}

func sgoFakeWriteAt(h *sgoHandle, off int, s string) (int, *sgoIOErr) {
	f := h.fake
	done := 0
	for done < len(s) {
		sgoLabPoint()
		if done > 0 && sgoTaskCancellation(sgoCurrent()) != nil {
			return done, &sgoIOErr{"Cancelled", done}
		}
		chunk := s[done : done+min(len(s)-done, sgoIOChunk)]
		pos := off + done
		if pos > len(f.node.data) {
			f.node.data = append(f.node.data, make([]byte, pos-len(f.node.data))...)
		}
		n := copy(f.node.data[pos:], chunk)
		f.node.data = append(f.node.data, chunk[n:]...)
		f.node.modTimeNs = sgoLabNowNs()
		done += len(chunk)
	}
	return done, nil
}

func sgoFakeTruncate(h *sgoHandle, size int) *sgoIOErr {
	sgoLabPoint()
	n := h.fake.node
	if size < len(n.data) {
		n.data = n.data[:size]
	} else if size > len(n.data) {
		n.data = append(n.data, make([]byte, size-len(n.data))...)
	}
	n.modTimeNs = sgoLabNowNs()
	return nil
}
