# cli: commands defined at run time (D184, D224)

`undisk` is the acceptance example for `std/cli` (`SGO-STD-044`), a command-line library whose
commands are values: the `undisk-cli` shape, where the command tree depends on state read at run
time.

- **`std/cli`**: the standard-library package (promoted from `cli/` in W40, D224). It has these parts:
  - **Commands:** `cli.Command` holds `Name`, `Summary`, `Description`, `Examples`, `Group`, `Hidden`, `Version`, `Flags`, `PersistentFlags`, `Args`, and a `Runner`.
  - **Tree:** the tree is built and extended at run time with `Add` (which replaces a command of the same name), `Find`, and `Ensure`.
  - **Flags and arguments:** typed as `String`, `Int`, `Float`, `Bool`, `Duration`, `Strings`, `Ints`. A `Float` must be a finite number (`strconv.ParseFloat` syntax). They can be required or have defaults, a list argument takes the remaining words, and `(*Call).ArgIndex` exposes the original `args` index for capability-scoped file access.
  - **Help and errors:** grouped help, `--help`, and `--version`. Errors name the command.
  - **Handlers:** a handler is an interface (`Run(ctx *sgo.Context, c *cli.Call) error`). There are no function fields and no generics.
- **`daemon/`**: a fake undisk daemon. It serves a profile over the granted socket
  `unix:undiskd.sock`, listing the commands the user's role may run (alice is an admin, bob is a viewer, anyone else is not logged in). It runs those commands against an in-memory store.
- **`undisk/`**: the CLI. It has static commands (`version`, `whoami`, `shell`) and commands built from the profile, which forward their values to the daemon. `shell` reads command lines from stdin and runs them over the same tree.
- **`main.sgo`**: starts the daemon in a nursery and runs one command line. With no arguments, it runs a scripted session and prints the transcript (`expected.txt`).

```
sgo run .                                   # the transcript
sgo build -o undisk . && ./undisk --user alice files ls --long
printf 'files ls\nwhoami\n' | ./undisk --user bob shell
sgo test ./...
sgo lab sweep -seeds 0..63 -expect expected.txt .
```

Durations are integer nanoseconds (`std/time`).

A failing command line exits with status 1 and one line on stderr (`undisk: ...`), through
`sgo.ExitError` (D186).
