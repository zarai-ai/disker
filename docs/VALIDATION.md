# Verification record

This file separates observed results from configured gates. No private drive
report is part of this repository.

## Published v1.0.0 release

[Disker v1.0.0](https://github.com/zarai-ai/disker/releases/tag/v1.0.0) is published
from commit
[`d1e8dc58bc058e84e93b36262cbc51384d1dcf9c`](https://github.com/zarai-ai/disker/commit/d1e8dc58bc058e84e93b36262cbc51384d1dcf9c).
The [release workflow](https://github.com/zarai-ai/disker/actions/runs/47206328334)
passed every step, including version agreement, canonical self-tests, package
creation, packed `npx` execution and attachment of the archive and checksum.
The [release-tag CI](https://github.com/zarai-ai/disker/actions/runs/47206326525)
and [main-candidate CI](https://github.com/zarai-ai/disker/actions/runs/47206119995)
also passed all four jobs.

The published
[disker-inspect-1.0.0.tgz](https://github.com/zarai-ai/disker/releases/download/v1.0.0/disker-inspect-1.0.0.tgz)
was downloaded and verified against
[SHA256SUMS.txt](https://github.com/zarai-ai/disker/releases/download/v1.0.0/SHA256SUMS.txt).
The archive is **80,711 bytes**, with SHA-256:

```text
99eadcbd958799845d5ae4b65aff405afa89c0715b23a0a404b6de9af6a77c10
```

The downloaded archive preserves the canonical runtime hash and executable modes,
with zero package dependencies and zero installation hooks. A fresh-cache check
using the public archive URL passed all five operations: ordinary-user `npx` help,
an isolated-prefix global installation, the installed version command, the
installed self-test suite and invalid-argument exit-code propagation. The suite
passed **124 tests**, with zero failures, errors or skips, under CPython 3.13.5
in 9.512655 seconds; invalid usage returned the expected exit code **13**. These
public installation checks used Node.js 24.22.3 and npm 11.19.1.

The release download and installation records are retained in
[Observed results](validation/observed-results.json), without transient local
run-directory paths. The package is distributed through GitHub Releases; no npm
registry package has been published.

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

## Earlier local package verification

The packed canonical source was byte-identical to the source identified above.
With Node.js 24.22.3 and npm 11.19.1, all six package checks passed: archive
creation, fresh-cache offline `npx --help`, literal-argument rejection, an
isolated-prefix offline install, the installed in-file suite, and propagation
of exit code 13 for invalid usage. The installed suite passed all **124 tests**
under `/usr/bin/python3` 3.13.5 with zero failures, errors or skips.

The `preserved_original` record in [Observed results](validation/observed-results.json)
identifies the archived input script. The top-level archive checksum and
`public_release` record identify the published v1.0.0 npm artifact. These are
different files. The JSON retains both package observations and public CI evidence.

The [GitHub repository](https://github.com/zarai-ai/disker) and v1.0.0 release are
public. Local, CI and public-release package execution and installation are
verified; the outstanding hardware integration coverage remains listed above.
