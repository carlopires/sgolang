# service

A Unix-socket service (D66). The root listens on `unix:svc.sock` inside the service nursery `n`;
`n.Start` returns only when the service is ready, that is when its workers are accepting. Five
clients each send a request and check the reply in a shared client nursery. Then one more client
connects and sits idle while the service is shut down by cancelling `n`: every worker's `Accept` or
`Read` reports cancellation, each per-connection scope releases its accepted connection, and `n`
releases the idle connection and listener after all workers exit.

    sgo run .                 # prints expected.txt
    sgo test ./...            # serving, one worker, more workers than clients, restart; quiescence (D64)
    sgo lab sweep -seeds 0..127 -expect expected.txt .

Scopes own every resource (SGO-RES-001..003): `n` owns the listener and idle connection, `cn` owns
all client connections, and each worker's inner nursery `k` owns one accepted connection. Nothing
is closed by hand, no close error is dropped, and every resource is released only after the tasks
using it have ended.

Its tests found a runtime bug, fixed in 98d1d5a6e5: two tasks waiting on one socket handle (workers
accepting on one listener) ended the program with `runtime: double wait`.
