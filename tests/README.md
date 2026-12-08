<!-- Generated from templates/tests/README.md.in; edit the template or config. -->
# In-file test harness

Runtime tests live in `src/tool.py`, beside the operational code. The identity generator and package checker carry their own `self-test` implementations. This directory contains instructions only.

Run from the repository root as an ordinary user. The in-file suites need no disk access, mounts, sudo, or reboot:

```sh
python3 -I src/tool.py self-test --json
python3 -I src/tool.py self-test --section terminal --json
python3 -I tools/project.py self-test
python3 -I tools/package_check.py self-test
python3 -I tools/project.py check
```

## Runtime coverage

`--section S1` through `--section S7` select the corresponding runtime test groups. The default is `all`. Add `--verbose` to display individual test names. JSON goes to stdout; test diagnostics go to stderr. Success exits zero and test failure exits 19. The result records actual test, failure, error, and skip counts, together with the stated integration limits.

Tests use temporary ordinary files, mocked device/mount responses, and owned child processes. Persistence fixtures redirect fstab and state paths into isolated directories. Terminal tests create their own pseudo-terminals; they do not change the caller's terminal settings or signal its process group.

Where installed, Bash, dash, and sh cases verify shell survival after a child exits, source-safe launcher refusal, caller-state preservation, expected EOF when a primary process finishes, and owned-subprocess cleanup after SIGINT/SIGTERM. A missing optional shell is not evidence that it was tested.

Configuration cases exercise a one-field name change, missing/malformed configuration, installation-relative resolution, launcher paths containing spaces, and preserved plan/fstab/ledger compatibility. The generator separately verifies rendered identity, drift detection, idempotent regeneration, escaping, and archived provenance.

These cases do not establish the cause of a particular terminal emulator window closing, physical-drive health, real mount behavior on a particular kernel, or cold-boot behavior. See [Forensics](../docs/FORENSICS.md) and [Validation](../docs/VALIDATION.md) for observed evidence and remaining limits. Do not give fixture tests production device access.

## Lint

Use a disposable Python 3.12 environment for pinned development tooling. The runtime compatibility matrix is independent of the lint environment:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m black --check src/tool.py tools/project.py tools/package_check.py
.venv/bin/python -m flake8 src/tool.py tools/project.py tools/package_check.py
.venv/bin/shellcheck --shell=sh bin/tool src/inspect-drive.sh
node --check bin/cli.cjs
```

The preserved script under `archive/` is excluded from lint and is not executed by CI. Black targets Python 3.8-compatible syntax at line length 88. Flake8 ignores E203, E501, and W503 to avoid formatting conflicts. Development packages are pinned directly; their transitive dependencies are not a frozen lockfile.

## Package installation checks

Build and inspect the actual package:

```sh
npm pack --dry-run --json
npm pack --ignore-scripts
python3 -I tools/package_check.py --manager npm --archive ./volstow-1.1.0.tgz
```

Repeat the last command with `--manager pnpm`, `--manager yarn`, and `--manager bun`. The checker requires Linux, a non-root user, and the selected manager on `PATH`. The Yarn target is Yarn 4. An unavailable prerequisite is reported as blocked rather than passed.

The checker installs the same archive twice into an isolated location. It compares required installed payload bytes with the archive, verifies the physical launcher returned by `--print-launcher`, checks help/version, and runs installed in-file tests. The npm route runs the full runtime suite; other managers run S1. It isolates manager caches/configuration, disables installation scripts, retains the user's actual home path, and removes its temporary files afterward.

Local archive checks establish installation and execution. They do not prove that a bare registry name resolves to this package. After publication, test the exact configured release through the registry as well:

```sh
python3 -I tools/package_check.py --manager npm --published --archive ./volstow-1.1.0.tgz
```

Registry mode also exercises the manager's one-off runner. JSON records which capabilities were tested, actual commands and exit codes, payload hashes, and unmet prerequisites. See [Validation](../docs/VALIDATION.md) for results actually observed for this release.

## Container fixture environment

`Dockerfile` runs CPython 3.12 with Bash/dash/sh as UID/GID 10001. Its source tree is root-owned; test files use a dedicated fixture directory. The suite opens its own PTYs, so an interactive Docker terminal is unnecessary:

```sh
docker build --pull --tag tool-selftest .
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --read-only --pids-limit 128 \
  --tmpfs /var/tmp/tool-fixtures:rw,exec,nosuid,nodev,mode=0700,uid=10001,gid=10001,size=128m \
  tool-selftest
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --read-only --pids-limit 128 \
  --tmpfs /var/tmp/tool-fixtures:rw,exec,nosuid,nodev,mode=0700,uid=10001,gid=10001,size=128m \
  tool-selftest self-test --section terminal --json
```

The private fixture tmpfs explicitly enables `exec` so copied launcher tests can run; this does not change the `noexec` policy for inspected filesystems. These commands expose no host mounts or block devices. The image build needs registry and distribution-package access; test containers have no network. The base image and package choices are in `Dockerfile`. A fixed image tag without a digest and fixed package versions does not make the build bit-for-bit reproducible.

## CI and evidence

The [workflow](../.github/workflows/ci.yml) defines the current runtime, lint, packaging, generated-file, and container checks. The selected matrix interpreter runs the canonical source; direct launchers deliberately exercise `/usr/bin/python3`, which can differ from the matrix interpreter.

Review actual job results and the [validation record](../docs/VALIDATION.md) before claiming a platform was tested. A configured job is not a completed run; fixture, archive, registry, container, and physical-device results remain separate evidence.
