# Terminal lifecycle forensic reproduction

## Finding and scope

The unchanged supplied script demonstrably terminates a shell when its contents are sourced or pasted through the non-root guard. Its top-level `exec python3` can also replace a calling shell when executed directly in that shell. Normal child execution isolates both effects: the unchanged script returned exit status 13 to an interactive parent, and that parent remained usable.

The archived bytes match the measured source. These observations establish mechanisms present in the supplied script. **They do not establish which launch method the user used or the exact cause of the user's terminal window closing.** No original invocation transcript, emulator configuration, desktop launcher, or user's interactive shell state was available.

## Examined artifact

- Repository preservation path: `archive/inspect-drive.original.sh`.
- Historical measurement path: `/workspace/scratch/8868fe540ed8/inspect-drive.sh`. The transcript commands below retain that actual path; they have not been rewritten to imply the archived copy was executed.
- Original SHA256: `a82cadfb41f74cc7dae30246af4d3e1b90bf744a16026ef5f2a681640a4d1203`.
- The measured original was read but never edited. Its SHA256 was verified before and after the experiments. The repository archive was then verified against the same SHA256.
- Experiment effective UID: 1000. Every execution of the unchanged original stopped at its non-root guard before entering Python or invoking device probes.
- Runtime: Linux 6.18.64 x86_64; CPython 3.12.16; GNU Bash 5.2.37.
- `/bin/sh` resolves to `/usr/bin/dash`; sh and dash entries are two invocation names for the same installed shell, not independent implementations.
- No Docker executable was available. No Docker image, distro matrix, real GUI terminal emulator, root execution of the original, mount, loop allocation, or block-device inspection was tested in these experiments.

## Relevant original statements

The top-level non-root guard is:

```bash
if (( EUID != 0 )); then printf 'ERROR=Run with sudo bash inspect-drive.sh\n' >&2; exit 13; fi
```

The original later hands off at top level:

```bash
exec python3 - <<'PY'
```

Its strict options, umask, and exports also occur at top level. Sourcing imports these effects into the caller before either termination mechanism occurs.

## Observed PTY matrix

| Experiment | Actual original executed? | Observed result |
|---|---|---|
| Interactive parent runs `bash inspect-drive.sh` | Yes, non-root guard only | Child status 13; parent prints survival marker and executes a second command |
| Interactive parent sources the file | Yes, non-root guard only | Parent shell exits 13; PTY reaches EOF; survival marker is absent |
| Original prefix pasted through non-root guard | Exact original prefix | Interactive shell exits 13; PTY reaches EOF |
| Minimal harmless top-level `exec python3` | Mechanism-only payload | Interactive shell is replaced; Python prints and exits 0; PTY reaches EOF |
| Same harmless exec inside a child Bash | Mechanism-only payload | Parent prints survival marker and executes a second command |
| Original is the PTY's primary command | Yes, non-root guard only | Primary process exits 13; PTY reaches EOF; no parent interactive shell exists |

PTY EOF demonstrates process/terminal-session completion. Whether a real terminal-emulator window closes, stays open, or displays an exit message depends on its configuration; no GUI behavior was observed here.

## Reproduction method and transcripts

The scratch harness used Python stdlib `pty.fork`, `select`, `os.read`, and `os.waitpid`. Each interactive experiment launched an isolated child shell with a distinct prompt; terminal echo was disabled so submitted commands were not confused with command output. A second command was sent only when the shell remained alive. Deadlines bounded every collection. Child sessions were terminated during cleanup.

The following commands were submitted **inside disposable child PTYs**, not the investigator's main shell. They are evidence transcripts, not directions to source the original in a working terminal.

### unchanged_original_normal_child

Command submitted:

```bash
bash /workspace/scratch/8868fe540ed8/inspect-drive.sh; rc=$?; printf 'CHILD_STATUS=%s\nPARENT_SURVIVED\n' "$rc"
```

Observed output:

```text
ERROR=Run with sudo bash inspect-drive.sh
CHILD_STATUS=13
PARENT_SURVIVED
FORENSIC> SECOND_COMMAND_ALIVE
```

Observed shell alive: `true`; exit code: `None`; PTY EOF: `false`.

### unchanged_original_sourced

Command submitted:

```bash
source /workspace/scratch/8868fe540ed8/inspect-drive.sh; printf 'PARENT_SURVIVED\n'
```

Observed output:

```text
ERROR=Run with sudo bash inspect-drive.sh
```

Observed shell alive: `false`; exit code: `13`; PTY EOF: `true`.

### unchanged_original_pasted_prefix

Command submitted:

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077
export LC_ALL=C.UTF-8 PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export HOLD_MOUNT="${HOLD_MOUNT:-0}" DEBUG="${DEBUG:-0}"
export TARGET="${TARGET:-}" TOP_N="${TOP_N:-20}" HASH_COUNT="${HASH_COUNT:-50}"
if (( EUID != 0 )); then printf 'ERROR=Run with sudo bash inspect-drive.sh\n' >&2; exit 13; fi
printf 'PARENT_SURVIVED\n'
```

Observed output:

```text
FORENSIC> FORENSIC> FORENSIC> FORENSIC> FORENSIC> FORENSIC> FORENSIC> ERROR=Run with sudo bash inspect-drive.sh
exit
```

Observed shell alive: `false`; exit code: `13`; PTY EOF: `true`.

### minimal_exec_replacement

Command submitted:

```bash
exec python3 - <<'PY'
print('REPLACEMENT_RAN')
PY
printf 'PARENT_SURVIVED\n'
```

Observed output:

```text
CONTINUE> CONTINUE> REPLACEMENT_RAN
```

Observed shell alive: `false`; exit code: `0`; PTY EOF: `true`.

### minimal_child_exec_isolated

Command submitted:

```bash
bash -c 'exec python3 -c '"'"'print("REPLACEMENT_RAN")'"'"''; printf 'PARENT_SURVIVED\n'
```

Observed output:

```text
REPLACEMENT_RAN
PARENT_SURVIVED
FORENSIC> SECOND_COMMAND_ALIVE
```

Observed shell alive: `true`; exit code: `None`; PTY EOF: `false`.

### unchanged_original_as_primary_terminal_command

Command submitted:

```bash
/bin/bash /workspace/scratch/8868fe540ed8/inspect-drive.sh
```

Observed output:

```text
ERROR=Run with sudo bash inspect-drive.sh
```

Observed shell alive: `false`; exit code: `13`; PTY EOF: `true`.

## Minimal mechanism reproductions

The smallest direct-exit mechanism is `exit 13` in the current shell. The original's guard determines when that statement is reached.

A harmless reproduction of the original's exec handoff is:

```bash
exec python3 - <<'PY'
print('REPLACEMENT_RAN')
PY
printf 'PARENT_SURVIVED\n'
```

In the disposable interactive PTY, `REPLACEMENT_RAN` appeared, `PARENT_SURVIVED` did not, and the primary process ended with status 0. This does not execute or stand in for a tested root/device path; it isolates shell replacement semantics.

## Proposed subshell envelope: observed feasibility

The candidate envelope places strict options, umask, exports, traps, and the Python command inside one POSIX subshell. Its harmless test payload was:

```sh
#!/bin/sh
(
set -eu
if (set -o pipefail) 2>/dev/null; then set -o pipefail; fi
umask 077
export PROBE_PARENT=changed
trap ':' USR1
python3 - <<'PAYLOAD'
import os, sys
print('WRAPPER_PAYLOAD')
sys.exit(int(os.environ['PROBE_RC']))
PAYLOAD
)
```

It was sourced in Bash, dash, and sh PTYs with payload exit codes 0 and 13. All six cases kept the caller alive, returned the correct code, and preserved the caller's options (`$-`), environment value, umask, and trap list. The caller's `errexit` setting was off. This validates the wrapper mechanism, not a final repository build that did not yet exist at the time of this experiment.

| Shell invocation | Payload status | Caller survived | Caller state preserved |
|---|---:|---|---|
| `/bin/bash` | 0 | yes | yes |
| `/bin/bash` | 13 | yes | yes |
| `/bin/dash` | 0 | yes | yes |
| `/bin/dash` | 13 | yes | yes |
| `/bin/sh` | 0 | yes | yes |
| `/bin/sh` | 13 | yes | yes |

A subshell cannot override a caller's existing policy to exit after any failed simple command (`set -e`). It also cannot keep a terminal primary process alive after that process has completed. Neither behavior should be claimed as fixed by launcher isolation alone.

## Tests to embed in the canonical file

The final implementation's stdlib `unittest` suite should contain these cases directly in its canonical Python source file (planned `src/disker.py`); no separate repository test implementation is needed:

1. Read the actual script bytes and assert the first line is the intended shebang, without BOM or preceding text. Run syntax-only parsing with available Bash, dash, and sh executables.
2. Launch the actual file's non-destructive help/version action as a child of an isolated interactive PTY. Verify a parent-survival marker and a later second-command marker.
3. Source the actual launcher in each available shell and verify preservation of caller flags, umask, traps, and selected environment values. If sourcing is intentionally unsupported, assert its documented refusal status (13) and caller survival; do not require successful dispatch. Set positional arguments before `.` for portable sourcing instead of relying on nonportable dot-command arguments.
4. Exercise a guaranteed non-destructive argument-error or source-refusal action. Verify its defined error status, caller survival with errexit off, and the same state preservation. All shell effects must remain inside the protective subshell.
5. Launch the actual help action as the PTY's primary command. Assert its expected status and EOF; do not assert that a nonexistent parent shell survives.
6. Treat GUI-emulator behavior, root/device acquisition, other Python versions, and container/distro coverage as separate unperformed checks until executed.

For CPython 3.8 compatibility, convert wait status using `os.WIFEXITED`, `os.WEXITSTATUS`, `os.WIFSIGNALED`, and `os.WTERMSIG`; `os.waitstatus_to_exitcode` is newer and should not be used by the embedded suite. Use `pty.fork` for a real controlling PTY rather than attaching a slave descriptor to a process without a controlling-terminal setup. Bound waits with `time.monotonic`, keep process cleanup in `finally`, and avoid real diagnostic actions in launcher tests.

## Reproduction artifacts and retention

The scratch-only files were `terminal_probe.py`, `terminal_forensics_results.json`, `terminal_wrapper_results.json`, and `terminal_environment.json`. They are experiment artifacts; the intended public repository should fold tests into its canonical source rather than copy the external scratch harness as a second test implementation.

The final report was generated from the captured JSON transcripts, then the original SHA256 was checked again. No user devices or original source bytes were modified.
