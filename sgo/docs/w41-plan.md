# W41 Plan — Embedded-Database Foundations (Random-Access File I/O, `FileLock`, Varints, `crc32`, `fnv`, `snappy`)

Spec target: **0.35.0** (D227–D230; `SGO-FILE-002` v7, `SGO-FILE-003` v5, `SGO-FILE-004` v2, `SGO-RES-001` v6, `SGO-RES-002` v7, `SGO-STD-014` v2, `SGO-STD-045`, `SGO-STD-046`, `SGO-STD-047`).

## Goals

Prepare S-Go for pure-S-Go embedded databases (BuntDB-style in-memory + AOF stores, BadgerDB-style LSM + value logs, BoltDB/`zcdb`-style B+tree paged stores, and clean-room SQL engines) while preserving strict capability confinement, structured resource lifetimes, zero ambient state, and deterministic `sgo lab` replay:

1. **Runtime random-access file I/O and scoped file locks (`D227`):**
   - `Dir.OpenRW(s sgo.Scope, path string) (*sgo.File, error)` (open or create without truncating; requires writable `Dir`).
   - `File.ReadAt(offset, limit int) (string, error)` (`pread`), `File.WriteAt(offset int, data string) (int, error)` (`pwrite`, sparse zero-extension), `File.Truncate(size int) error` (`ftruncate`).
   - `Dir.Lock(s sgo.Scope, path string) (*sgo.FileLock, error)`, `*sgo.FileLock` (`Close`, `MoveTo`, scoped resource in `SGO-RES-001/002`), and `sgo.IsLocked(err error) bool` via non-blocking `flock(LOCK_EX | LOCK_NB)` (with deterministic lab lock state).
2. **`std/encoding/binary` varints (`SGO-STD-014` v2, `D228`):** `MaxVarintLen64`, `AppendUvarint`, `PutUvarint`, `Uvarint`, `AppendVarint`, `PutVarint`, `Varint` (ZigZag overflow-safe across full 64-bit `int`).
3. **`std/hash/crc32` (`SGO-STD-045`, `D229`):** `IEEE`, `Castagnoli`, `Koopman`, frozen lookup tables (`sgo.Freeze`), `Update`, `Checksum*`, and `hash.Hash` (`New*`).
4. **`std/hash/fnv` (`SGO-STD-046`, `D229`):** 32-bit and 64-bit FNV-1 / FNV-1a (`Sum32*`, `Sum64*`, `New32*`, `New64*`) via `std/bits` wrapping multiplication.
5. **`std/compress/snappy` (`SGO-STD-047`, `D230`):** Pure-S-Go Google Snappy block encoder/decoder (`MaxEncodedLen`, `Encode`, `DecodedLen`, `Decode`) with multi-64 KiB block support, copy-1/2/4 overlapping RLE, and strict corruption checking.

## Deliverables

- Runtime & compiler updates: `src/runtime/sgo_io*.go`, `src/runtime/sgo_io_sys_darwin_arm64.s`, `src/runtime/sgo_res.go`, `src/sgo/{io,task}.go`, `src/cmd/compile/internal/{types2/sgo*.go, sgoadmit/admit_expr.go}`, `src/runtime/sgo_io_test.go`
- Pure-S-Go stdlib packages: `src/sgostd/encoding/binary/varint.sgo`, `src/sgostd/hash/crc32/`, `src/sgostd/hash/fnv/`, `src/sgostd/compress/snappy/`, plus `test-std-diff.py` differential coverage against Go
- Conformance fixtures: `file-random-access`, `lab-file-random-access`, `file-lock-readonly`, `file-lock-escape`, `std-hash-checksum`, `std-snappy-basic`
- Spec & metadata freeze (`0.35.0`) + TCB/inventory update verified by full 47-step EC2 `linux/amd64` spot gate and cross-target builds (`darwin/arm64`, `linux/arm64`).
