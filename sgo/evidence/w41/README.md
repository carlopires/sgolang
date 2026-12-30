# W41 evidence: Embedded-database foundations (random-access file I/O, `FileLock`, varints, `crc32`, `fnv`, `snappy`)

Spec 0.35.0 (D227–D230). Branch `w41`; verified on ephemeral `linux/amd64` EC2 spot (`sgo/scripts/ec2.sh gate`) with full 47-step verification.

## What changed

- **Runtime random-access file I/O and scoped `*sgo.FileLock` (`SGO-FILE-002` v7, `SGO-FILE-003` v5, `SGO-FILE-004` v2, `SGO-RES-001` v6, `SGO-RES-002` v7, D227):**
  - Added `Dir.OpenRW(s, path)` (confined open/create read-write without truncating), `File.ReadAt(offset, limit)` (`pread`, bypassing sequential offset and read buffer), `File.WriteAt(offset, data)` (`pwrite`, sparse zero-extension), and `File.Truncate(size)` (`ftruncate`), with full syscall support on `linux/amd64`, `linux/arm64`, and `darwin/arm64` plus deterministic `sgo lab` fake-file backing.
  - Added `Dir.Lock(s, path) (*sgo.FileLock, error)`, `*sgo.FileLock` (`Close`, `MoveTo`, scoped built-in resource with static escape checking and `sgo.Go` promotion), and `sgo.IsLocked(err)` backed by non-blocking `flock(LOCK_EX | LOCK_NB)` in production and deterministic per-node locking in `sgo lab`.
  - Added runtime test `TestSGoRandomAccessAndFileLock`.
- **`std/encoding/binary` varints (`SGO-STD-014` v2, D228):**
  - Added `MaxVarintLen64`, `AppendUvarint`, `PutUvarint`, `Uvarint`, `AppendVarint`, `PutVarint`, and `Varint` (ZigZag overflow-safe across full 64-bit `int`), differentially tested against Go in `sgo/scripts/test-std-diff.py`.
- **`std/hash/crc32` (`SGO-STD-045`, D229) and `std/hash/fnv` (`SGO-STD-046`, D229):**
  - Added pure-S-Go `std/hash/crc32` (frozen IEEE and Castagnoli tables via `sgo.Freeze`, arbitrary polynomial `MakeTable` including `Koopman`, `Update`, `Checksum*`, streaming `hash.Hash`) and `std/hash/fnv` (32/64-bit FNV-1 and FNV-1a via `std/bits`), differentially tested against Go in `sgo/scripts/test-std-diff.py`.
- **`std/compress/snappy` (`SGO-STD-047`, D230):**
  - Added pure-S-Go Snappy block compression (`MaxEncodedLen`, `Encode`, `DecodedLen`, `Decode`) supporting multi-64 KiB blocks, LZ77 hash-table matching, copy-1/2/4 overlapping run-length decoding, and strict bounds/corruption checking.
- **Conformance fixtures:**
  - Added `file-random-access`, `lab-file-random-access`, `file-lock-readonly`, `file-lock-escape`, `std-hash-checksum`, and `std-snappy-basic`.

## Checks

| Check | Result |
|---|---|
| `sgo/scripts/std-api-check.py` | 47 packages, 1,203 exported declarations match `SPEC-STD.md` exactly |
| `sgo/scripts/test-std.py` | 47 packages, 125 tests passed (`encoding/binary` 2/2, `hash/crc32` 1/1, `hash/fnv` 1/1, `compress/snappy` 2/2) |
| `sgo/scripts/test-std-diff.py` | 14,875 checks identical to Go (incl. `binary` varints, `crc32` IEEE/Castagnoli/Koopman, `fnv` 32/32a/64/64a) |
| `sgo/scripts/runtime-lane.sh` | `TestSGoRandomAccessAndFileLock` and full runtime lane pass (incl. `-race`) |
| `sgo/scripts/conformance.py run` | 858 passed, 0 failed of 858 (incl. `file-random-access`, `lab-file-random-access`, `file-lock-readonly`, `file-lock-escape`, `std-hash-checksum`, `std-snappy-basic`) |
| Cross-target compilation | `darwin/arm64`, `linux/amd64`, and `linux/arm64` build cleanly |
| Full EC2 spot gate (`sgo/scripts/ec2.sh gate --image`) | All 47 gate steps pass |
