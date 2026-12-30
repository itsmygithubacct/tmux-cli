# `tb` — tmux CLI for humans and LLMs

`tb` is a single-binary command-line companion to the dashboard. It shares
all the same library code and is deliberately shaped so a shell user and a
language-model tool-use loop both feel at home.

**Design contract:**

- Auto-detects TTY. Tables with colour on a terminal; plain/JSON when piped.
- `--json` flag on every verb emits a **stable** envelope (see below).
- Exit codes are **stable** and distinct per failure class.
- No interactive prompts. Destructive ops require `-f`/`--force`.
- Verbs are **idempotent** where they can be (`--json` mode especially):
  `kill` of a dead session succeeds quietly; `new` on an existing name
  errors out clearly; nothing requires "check-then-act" round-trips.
- Deterministic targeting: always `session[:window[.pane]]`, never an
  implicit "last session".

## Running

```bash
python3 tb.py <verb> [args]
# or
chmod +x tb.py && ln -s $PWD/tb.py ~/bin/tb
tb <verb> [args]
```

## Global flags

Accepted both before **and** after the verb (shared parent parser):

| Flag | Effect |
|---|---|
| `--json` | emit JSON; envelope is `{ok: true, data}` or `{ok: false, error, code, exit}` |
| `--quiet`, `-q` | suppress non-error output on success |
| `--no-header` | for table verbs, skip the header row |
| `--version` | print version |
| `-h`, `--help` | help (also per-verb: `tb VERB --help`) |

## Targets

Target syntax is uniform: `session`, `session:window`, or
`session:window.pane`. Every verb that takes a target accepts any of those
three forms. Most verbs operate on the session's active pane when the
target doesn't specify one.

Session names cannot contain whitespace, `:`, or `.` — `tb new` enforces
this.

## Exit codes

| Code | Symbol | Meaning |
|---:|---|---|
| 0 | — | success |
| 1 | — | generic error |
| 2 | `EUSAGE` | usage error (bad args/flags) |
| 3 | `ENOENT` | session not found |
| 4 | `EEXIST` | session already exists |
| 5 | `ETIMEDOUT` | operation timed out |
| 6 | `ENOSERVER` | no tmux server is running |
| 7 | `ETMUX` | tmux command failed unexpectedly |
| 8 | `ESTATE` | tmux-cli/tmux-browse state is corrupt or unwritable |
| 9 | `EAUTH` | dashboard auth failed (dashboard-only, not `tb`) |
| 130 | — | interrupted (SIGINT / Ctrl-C) |

`ls`, `exists`, `snapshot`, and every `logs` subcommand are deliberately exempt from the
"no tmux server" short-circuit — they have meaningful zero-session
behaviour (empty list / exit 3 / empty payload).

## JSON envelope

Success:

```json
{"ok": true, "data": <verb-specific payload>}
```

Failure (emitted to `stderr`):

```json
{"ok": false, "error": "no such session: foo", "code": "ENOENT", "exit": 3}
```

`code` is stable. `error` is the human message and may change phrasing
between versions.

## Verbs

### Read

#### `tb ls [--running] [--attached]`

Table of sessions: name, windows, attach count, idle, created-ago.
`--running` limits to sessions with activity in the last 30 s;
`--attached` limits to those with ≥ 1 attached client.

```
$ tb ls
SESSION   WIN  ATT  IDLE  CREATED
notes     1    0    5m    1d ago
work      1    1    12s   2h ago
```

#### `tb show <target>`

One session with its panes as a table (window, pane, window name, current
command, pid, cwd, active flag).

```
$ tb show work
work   1 windows, 1 attached
W  P  WINDOW-NAME  CMD   PID    CWD            ACTIVE
0  0  bash         vim   12345  /workspace/proj  True
```

#### `tb capture <target> [-n LINES] [--ansi]`

Dumps `tmux capture-pane` output as plain text. `--ansi` preserves escape
sequences (`tmux -e`). Default lines: 2000.

```bash
tb capture work -n 500 > /tmp/work.log
tb capture work --json | jq -r .data.content
```

#### `tb tail <target> [-n LINES] [-f] [--interval SEC]`

Print recent pane content; `-f` polls every `--interval` seconds (default
0.5) and appends new suffix lines. Ctrl-C to stop. If the pane redraws
(cleared, scrolled far), prints `--- pane redrew ---` and replays.

#### `tb exists <target>`

Silent. Exit 0 if session exists, exit 3 if not. The cheapest existence
probe.

```bash
tb exists work && tb exec work -- ./run_tests.sh
```

### Permanent logs

tmux-cli stores lossless, per-pane history under
`~/.gpu_terminal/tmux-cli/logs`. Completed segments are compressed with
`zstd -3` and are never deleted automatically.

```bash
tb logs                              # newest-first capture list
tb logs list --session work
tb logs show CAPTURE                 # reconstruct one pane stream
tb logs grep -i 'migration'          # search across segment boundaries
tb logs path [CAPTURE]
tb logs verify [CAPTURE]
tb logs recover                      # retry spools + copy in legacy logs
tb logs manual
```

Capture IDs accept unambiguous prefixes. `show --json` returns content as
base64. `grep` exits 1 when it finds no matches. All log commands work after
the tmux server has exited.

The storage layout, privacy model, direct `zstd`/`zstdgrep`/`rg -z` commands,
recovery behavior, and legacy `~/.tmux-browse/session-logs` migration are
documented in **[logging.md](logging.md)**.

### Config

#### `tb config [show]`

Prints the current dashboard config from
`~/.tmux-browse/dashboard-config.json`. In plain mode it renders a two-column
table; in `--json` mode it emits `{path, config}`.

```bash
tb config
tb config --json
```

#### `tb config get <key>`

Prints one config value. Useful in shell scripts and for checking the current
agent step budget.

```bash
tb config get agent_max_steps
```

#### `tb config set <key> <value>`

Updates one key in `dashboard-config.json`, then normalizes and persists the
whole file through the same rules the dashboard uses. Booleans accept common
string forms such as `true`, `false`, `on`, and `off`.

```bash
tb config set agent_max_steps 20
tb config set auto_refresh true
```

#### `tb config reset`

Writes the built-in dashboard defaults back to
`~/.tmux-browse/dashboard-config.json`.

```bash
tb config reset
```

### Write

#### `tb send <target> <text...>`

Sends literal keystrokes, **without Enter**. Multiple args are joined by a
single space (tabs, embedded newlines, or exact whitespace are lost in the
join — use `tb paste` for anything non-trivial). `tmux send-keys -l`
under the hood.

```bash
tb send work "echo hi"      # types 'echo hi' — still at the prompt
tb send work "echo hi" "x"  # types 'echo hi x'
```

#### `tb type <target> <text>`

`send` + `Enter`. The "run this one line" convenience.

```bash
tb type work "cd /tmp && ls"
```

#### `tb key <target> <key...>`

Sends one or more tmux key names. Common names: `Enter`, `Escape`, `Tab`,
`BSpace`, `Space`, `Up`, `Down`, `Left`, `Right`, `Home`, `End`, `PageUp`,
`PageDown`, `C-a`..`C-z`, `M-a`..`M-z`, `F1`..`F12`.

```bash
tb key work C-c             # send SIGINT
tb key work Escape : q Enter  # :q in vim
```

#### `tb paste <target>`

Reads stdin, loads it into a tmux buffer, and pastes it into the pane with
`paste-buffer -d`. Preserves newlines; better than `send` for multi-line
blobs or text with special characters. Refuses to run with stdin attached
to a TTY (would hang forever).

```bash
tb paste work < big_script.txt
echo -e "line1\nline2" | tb paste work
```

#### `tb exec <target> [--timeout N] [--strategy S] -- <cmd...>`

**The load-bearing verb for LLM workflows.** Runs a command in the pane,
waits for it to complete, returns its output and exit status.

```bash
$ tb exec work --timeout 10 -- ls -1 | head -3
Cargo.toml
README.md
src

$ tb exec work --json --timeout 30 -- "pytest -q tests/core"
{"ok": true, "data": {
  "ok": true, "exit_status": 0, "output": "…44 passed…", "duration": 12.3
}}
```

**Two strategies**, auto-selected from `pane_current_command`:

- **Sentinel** (default for Bourne-compatible shells such as bash, zsh, sh,
  dash, and ksh): wraps the
  command in `printf` markers and waits for the END sentinel to appear in
  the scrollback. Returns the real `exit_status` and the output captured
  between the markers. Reliable — "saw the sentinel, we're done." If the
  command emits more than the ~5000-line capture window holds, the START
  marker scrolls off the top; the result then carries `"truncated": true`
  (and the plain-mode status line shows `TRUNCATED`) so a partial capture
  is never mistaken for the complete output.
- **Idle** (used for non-shell panes and non-Bourne shells such as fish/csh):
  sends the command,
  polls until the pane has been silent for `--idle-sec` seconds (default 2),
  returns the captured diff. `exit_status` is `null` in this mode —
  silence isn't a proof of completion for backgrounded work.

Force one with `--strategy {sentinel,idle}`. `--timeout` is the overall
deadline; on timeout exits 5 (`ETIMEDOUT`) and, by default, sends `C-c` to
the pane so the orphaned command doesn't keep emitting sentinels into the
next `exec` call. Use `--no-interrupt` for fire-and-leave semantics.

`--clear` sends `C-u C-k` before the wrapper, resetting any half-typed
readline buffer. Recommended in LLM loops where you can't be sure the pane
was sitting at a clean prompt.

Caveat: `&`-backgrounded commands always return `exit_status: 0` in
sentinel mode — `$?` after the fork is the shell's view, not the job's.
Idle mode returns `null` for such commands (more honest).

Use `--` to separate the command from tb flags:

```bash
tb exec work --timeout 5 --clear -- pytest -x --lf
tb exec work --json --strategy idle --idle-sec 5 -- python repl.py
tb exec work --timeout 60 --no-interrupt -- long-build.sh  # keep running past deadline
```

### Lifecycle

#### `tb new [name] [--cwd DIR] [--cmd CMD] [--auto] [--attach]`

Creates a detached session. `--auto` generates a random name (prints it on
stdout for capture). `--cwd` sets the starting directory; `--cmd` runs a
command in the first pane. `--attach` `exec()`s into `tmux attach` — only
valid from a TTY.

```bash
tb new work                           # plain
tb new build --cwd ~/src/proj --cmd "make watch"
NAME=$(tb new --auto)                 # for scripts/agents
```

Exits 4 (`EEXIST`) if the name is taken; 2 (`EUSAGE`) for invalid names.

#### `tb range <count> <command> [--name BASE] [--start I] [--cwd DIR] [--no-run] [--no-log]`

Batch-creates `count` sessions named `<base>_1 .. <base>_N` and runs
`command` in each. The base name defaults to the first word of `command`;
override with `--name`/`-n`. `--start` shifts the first numeric suffix
(default 1). `--cwd` sets the starting directory for every session;
`--no-run` creates the sessions but skips running the command; `--no-log`
opts out of pipe-pane logging. Pre-checks for name clashes and, on a
mid-batch failure, reports the sessions created so far. Bootstraps a tmux
server if none is running.

```bash
tb range 4 "pytest -q"                 # pytest_1..pytest_4, each runs pytest
tb range 3 "make watch" --name build --start 0
NAMES=$(tb range 5 "bash" --no-run --json | jq -r '.data.sessions[]')
```

#### `tb stagger (<text> | --key KEY...) --name BASE [--idle SEC] [--timeout SEC] [--start I]`

Drives an existing `<base>_N` range group **one idle pane at a time**: sends
input to the first member, waits for that pane to fall idle, then moves to
the next. Provide exactly one of a positional `text` line (Enter appended) or
`--key` with one or more named keys (`--key Enter`, `--key C-c`). `--name`/`-n`
selects the `<base>`; `--idle` is the quiet window that counts as idle
(default 2s); `--timeout` is the per-pane idle-wait deadline (0 = no timeout);
`--start` is the lowest index to include. The last pane is not waited on (it
may be a long-running interactive process).

```bash
tb stagger "make deploy" --name build          # type into build_1, build_2, … in turn
tb stagger --key C-c --name build              # send Ctrl-C to each in sequence
```

#### `tb kill <target> [-f]`

Kills the tmux session. Requires `-f`/`--force` when stdout is a TTY.
When stdout is **not** a TTY (piped / in a script), no confirmation is
needed. With `--json`, `kill` of a non-existent session is idempotent and
returns `{already_gone: true}` instead of error.

#### `tb rename <old> <new>`

Renames a session.

#### `tb attach <target>`

Selects the requested window/pane, then `exec()`s into `tmux attach-session`.
Only useful from an interactive TTY. Detaching returns to the process that
launched `tb`.

### Observe

#### `tb wait <target> [--idle SEC] [--timeout SEC] [--jobs]`

Blocks until the pane has been silent for `--idle` seconds: no change in its
text, colours, scrollback size or cursor. Default idle: 2. `--timeout 0`
(default) means no timeout; any positive value exits 5 on expiry. Exits 3 if
the session or pane goes away while waiting. The pane that is active at the
start is the one watched, even if another window is selected later.

Silence is not proof of completion: a program that thinks without printing
looks idle. Choose an `--idle` longer than its longest quiet spell.

`--jobs` (Linux only) also treats the pane as busy while a command started by
its program is still running. Use it for coding agents, which can sit with a
still screen until a background command ends. On expiry, the message names what
is still running. Two limits: a server the agent leaves running keeps the pane
busy, so pair `--jobs` with `--timeout`; and wake-ups with no local process,
such as a built-in timer or a remote job, cannot be seen.

```bash
tb wait agent --idle 30 --jobs --timeout 3600
``` Pairs nicely with `send` to say "fire
command, wait for the shell to be ready again, read."

```bash
tb type work "make test" && tb wait work --idle 3 --timeout 300
tb capture work -n 200
```

#### `tb watch <target> [--interval SEC]`

Streams change events to stdout. In default mode, prints a timestamp and
the pane's last line whenever output changes. With `--json`, emits one
JSON object per event (**newline-delimited JSON, not the `{ok, data}`
envelope** — streaming consumers find NDJSON easier). Ctrl-C to stop.

```
$ tb watch work
[14:02:11] Running tests…
[14:02:14] ok 1 - foo
[14:02:14] ok 2 - bar
```

### Web (dashboard-integrated)

#### `tb web start <session> [--bind ADDR]`

Ensures the dashboard's ttyd is running for this session. Idempotent.
Prints the URL (or the JSON payload). Uses the same `~/.tmux-browse/ports.json`
registry as the dashboard, so the port is stable. In `--json` mode the payload
includes `session`, `port`, `pid`, `already`, `scheme`, and `url`, so callers
do not need to guess whether the ttyd endpoint is `http` or `https`.

The ttyd listener binds to `127.0.0.1` by default. Remote exposure must be
explicit with `--bind ADDR` or `TB_TTYD_BIND`; remember that this endpoint is
a writable terminal, so non-loopback binds require an appropriate firewall or
authentication proxy.

#### `tb web stop <session>`

Stops the ttyd. The tmux session is untouched.

#### `tb web url <session>`

Prints the ttyd URL for this session (if a port is assigned). Does not
start ttyd. Host defaults to `localhost`; override with `TB_DASHBOARD_HOST`.
The emitted scheme follows the stored ttyd state, so HTTPS dashboards return
HTTPS ttyd URLs as well.

### Agent (extension)

The full `tb agent ...` verb tree — `add`, `ls`, `remove`, `repl`,
one-shot prompt loop, `cycle`, `work`, sandbox modes — is contributed
by the
[tmux-browse-agent](https://github.com/itsmygithubacct/tmux-browse-agent)
extension. Install it from the dashboard's **Config > Extensions** or
with `make install-agent` on a headless host. Until installed,
`tb agent` errors with "unknown verb". See the extension's README for
the full surface.

### Bulk (for LLM context)

#### `tb snapshot [--human] [--tmux-only] [--capture TARGET --lines N]`

One call, all the state: sessions, per-pane info, ttyd assignments, port
range, dashboard status, tmux server state. Default output is JSON so an
agent can consume it in one go. Pane rows include both the human target
indices (`window`, `pane`) and tmux's stable `pane_id`.

```json
{"ok": true, "data": {
  "now": "2026-04-20T…Z",
  "host": "…",
  "tmux_server": true,
  "sessions":  [ … ],
  "panes":     [ … ],
  "ttyd":      { "assignments": {…}, "running": [ … ], "port_range": [7700, 7799] },
  "dashboard": { "listening": true,  "port": 8096 }
}}
```

`--human` prints a four-line summary instead.

Polling UIs can use `--tmux-only` to omit dashboard, ttyd, port-registry, and
socket probes. Adding `--capture SESSION:WINDOW.PANE` folds one pane preview
into that same response instead of starting a second `tb` process:

```sh
tb --json snapshot --tmux-only --capture work:0.0 --lines 80
```

The optional `data.capture` object contains `target`, `lines`, `content`, and
`error`. A disappearing pane is reported in `capture.error` without discarding
the otherwise valid session snapshot.

#### `tb describe <target>`

Prose summary suitable for LLM context:

```
$ tb describe work
Session 'work': 1 windows, 1 attached, idle 12s.
  * 0.0 bash  cmd=vim  pid=12345  cwd=/workspace/proj
ttyd: port 7702, running (pid 881122)
```

With `--json`, returns both the structured data and the rendered text.

## Environment variables

| Variable | Effect |
|---|---|
| `TB_DASHBOARD_HOST` | host used when building URLs in `tb web url/start` (default `localhost`) |
| `TB_TTYD_BIND` | listener address for `tb web start` (default `127.0.0.1`; `--bind` takes precedence) |
| `TB_SESSION_LOG_MAX_BYTES` | maximum disposable activity-tail size per session (default 10 MiB; newest 8 MiB retained for idle detection) |
| `TB_SESSION_LOG_SEGMENT_BYTES` | uncompressed bytes per permanent pane segment before atomic `zstd -3` rollover (default 8 MiB) |
| `TB_COLOR` | `always` / `never` to override TTY detection for colour output |
| `NO_COLOR` | if set (any value), disables colour |

## Troubleshooting

- **`tb: no tmux server is running` (exit 6).** No tmux sessions exist at all.
  Start one with `tmux new -d -s work` or `tb new work`.
- **`tb: exec timed out after Ns waiting for END sentinel` (exit 5).** The
  command is still running, or the pane isn't a shell. Increase `--timeout`,
  or switch to `--strategy idle`.
- **`tb paste` output looks weird / mangled.** Terminal may have
  bracketed-paste or auto-indent enabled. `tb paste` uses `load-buffer` +
  `paste-buffer -d`, which is usually clean; but if your shell hooks
  intercept paste, try `tb type` one line at a time instead.
- **`tb exec` returned `exit_status: null`.** That means the idle strategy
  was used (the pane wasn't a shell when the command started). Output is
  the captured diff. Force sentinel with `--strategy sentinel` if the pane
  actually is a shell.
- **A capture is `pending`.** Its plaintext is intact under
  `~/.gpu_terminal/tmux-cli/logs/live`. Install `zstd`, resolve any disk or
  permission problem shown in `runtime/logging-errors.log`, then run
  `tb logs recover`.
- **Port collision when starting a ttyd.** `tb web start` refuses to stomp
  a port already in use and returns `{note: "port already in use"}`. Kill
  the offender or pick a different range in `lib/config.py`.

## See also

- [docs/recipes.md](recipes.md) — practical human and LLM recipes.
- [docs/dashboard.md](dashboard.md) — the web dashboard that shares this library.
- [docs/architecture.md](architecture.md) — design decisions.
