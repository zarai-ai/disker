# Verification record

This file separates observed results from configured gates. No private drive
report is part of this repository.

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
| Compatibility syntax | CPython 3.8 grammar accepted; this is not a 3.8 execution claim |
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

## Configured, not executed here

GitHub Actions configures Python 3.8/3.12, Node 22, linting, package execution and an
unprivileged Docker harness. The local environment has no Docker engine or Python
3.8 interpreter. No remote CI run, cold boot, physical SSD acquisition or real
fstab transaction is claimed. The user's original GUI-terminal incident remains
unattributed beyond the documented reproducible shell-exit mechanisms.

## Package verification

The packed canonical source was byte-identical to the source identified above.
With Node.js 24.22.3 and npm 11.19.1, all six package checks passed: archive
creation, fresh-cache offline `npx --help`, literal-argument rejection, an
isolated-prefix offline install, the installed in-file suite, and propagation
of exit code 13 for invalid usage. The installed suite passed all **124 tests**
under `/usr/bin/python3` 3.13.5 with zero failures, errors or skips.

The final archive was repacked after this documentation was updated; runtime
bytes were unchanged and rechecked. Release-file hashes accompany the downloadable
artifacts. [Observed results](validation/observed-results.json) contains the
machine-readable source, installed-package and static-check results.

The public GitHub repository has been created. GitHub CI and release publication
are the next verification steps. npm registry publication remains pending; local
execution and local package installation are verified.
