# Verification record

This file separates observed results from configured gates. No private drive
report is part of this repository.

## Observed in public CI

[GitHub Actions run 47204136425](https://github.com/zarai-ai/disker/actions/runs/47204136425)
passed all four jobs for commit
[`aa47483f1823d9aae2ded700200f6c39eeead9c3`](https://github.com/zarai-ai/disker/commit/aa47483f1823d9aae2ded700200f6c39eeead9c3).
The jobs ran on Ubuntu 22.04.5 runners. The Python 3.8 and Docker results below
come from executed tests, in addition to the local checks recorded later.

| Public job | Observed result |
| --- | --- |
| [Python 3.8.18](https://github.com/zarai-ai/disker/actions/runs/47204136425/job/144603530955) | Full suite: **124 passed** in 9.563095 s. Separate terminal suite: **7 passed** in 5.597053 s. |
| [Python 3.12.16](https://github.com/zarai-ai/disker/actions/runs/47204136425/job/144603530877) | Full suite: **124 passed** in 10.613034 s. Separate terminal suite: **7 passed** in 5.852041 s. |
| [Unprivileged Docker fixtures, Python 3.12.16](https://github.com/zarai-ai/disker/actions/runs/47204136425/job/144603531137) | Full suite: **124 passed** in 12.804483 s. Separate terminal suite: **7 passed** in 8.570195 s. |
| [Lint and package, Node.js 22.23.5 / npm 10.9.9](https://github.com/zarai-ai/disker/actions/runs/47204136425/job/144603531013) | Black, flake8, ShellCheck, Node syntax, package creation, isolated offline `npx` execution and isolated offline package installation passed. |

Every listed suite finished with **zero failures, errors or skips**. The seven
terminal cases are also included in the full suite; the separate run is a repeat
of those cases. These durations describe fixture execution, not disk performance.
The Docker harness ran without network access or host-device passthrough, with
all capabilities dropped, no new privileges, a read-only container filesystem
and a writable temporary fixture directory.

## Observed locally

| Check | Result |
| --- | --- |
| Canonical in-file suite | **124 passed**, zero failures, errors or skips |
| Interpreter for the recorded suite | CPython 3.12.16 |
| Suite duration on this runner | 9.881 seconds; not a disk benchmark |
| Terminal lifecycle | PTY parent survival, safe source refusal and caller-state preservation under Bash, dash and sh |
| Signals | Owned child reaping, allocation-boundary ownership and cleanup cases |
| Persistence | 66 fixture tests, including current UUID identity, overlaps, recovery and rollback |
| Formatting | Black 24.8.0 check passed |
| Python lint | flake8 7.1.1 passed using the committed config |
| Shell lint | ShellCheck 0.10.0 passed on active POSIX launchers |
| Node syntax | `node --check bin/disker.cjs` passed |
| Compatibility syntax | CPython 3.8 grammar accepted locally; actual 3.8.18 execution is recorded above |
| Archive provenance | Original bytes match `archive/PROVENANCE.json` |

The tested canonical source SHA-256 is:

```text
bcae2689c76dedf72a9515d18dd527e1884ee15790880e866fb8d32c2ba124a1
```

The in-file cases use ordinary temporary files, mocked device/mount boundaries,
and disposable child PTYs. Bash and dash are distinct tested shells; `sh` is the
installed dash alias. Tests do not modify a real block device or mount filesystem
images. The streaming traversal regression also failed against the original eager
walk, demonstrating that it detects enumeration before entry inspection.

## Integration coverage still outstanding

Neither the local checks nor the public CI run exercised physical SSD acquisition,
a real filesystem mount, a real `/etc/fstab` transaction or a cold boot. Persistence
and mount lifecycle coverage use synthetic fixtures. The user's original
GUI-terminal incident remains unattributed beyond the documented reproducible
shell-exit mechanisms.

## Package verification

The packed canonical source was byte-identical to the source identified above.
With Node.js 24.22.3 and npm 11.19.1, all six package checks passed: archive
creation, fresh-cache offline `npx --help`, literal-argument rejection, an
isolated-prefix offline install, the installed in-file suite, and propagation
of exit code 13 for invalid usage. The installed suite passed all **124 tests**
under `/usr/bin/python3` 3.13.5 with zero failures, errors or skips.

The archive hash in [Observed results](validation/observed-results.json) identifies
the recorded local package build. Documentation and asset updates change archive
bytes even when runtime bytes are unchanged; release checksums must identify the
final published artifacts. The JSON also records the public CI run, commit, job
links and suite results alongside the retained local evidence.

The [GitHub repository](https://github.com/zarai-ai/disker) is public, and the CI run
above passed. GitHub release publication remains pending. No npm registry package
has been published; local and CI package execution and installation are verified.
