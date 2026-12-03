# In-file test harness

All test implementations live in `src/disker.py`, beside the operational code.
This directory contains instructions only. Run from the repository root as an
ordinary user; no disk, mount, sudo, or reboot is required:

```sh
python3 -I src/disker.py self-test --json
python3 -I src/disker.py self-test --section terminal --json
```

`--section S1` through `--section S7` select the corresponding in-file test
groups. The default is `all`. Add `--verbose` to display individual test names.
The JSON result goes to stdout; test diagnostics go to stderr. A successful
suite exits zero. Failure exits 19. JSON records the actual test, failure,
error, and skip counts and explicitly states that real mount integration was
not tested. Count changes are expected when regression tests are added.

## Scope and boundaries

The suite uses temporary ordinary files, mocked device/mount responses, and
child processes. Persistence tests redirect fstab and state paths to isolated
fixture directories. Terminal tests create their own pseudo-terminals; they
do not change the caller's terminal settings or signal its process group.
They exercise Bash, dash, and sh where installed, shell survival after a child
exits, source-safe launcher refusal, caller-state preservation, expected EOF
when the primary process finishes, and cleanup of owned subprocesses after
SIGINT/SIGTERM. A missing optional shell is not evidence that it was tested.

These tests cannot establish the cause of a particular terminal emulator's
window closing, physical-disk health, filesystem recovery, real mount safety
on a particular kernel, or reboot behavior. See `docs/FORENSICS.md` for the
observed original-script reproduction and its limits. Never give this harness
production device access to expand its test coverage.

## Lint and package checks

Use a disposable Python 3.12 environment for pinned development tooling. The
runtime matrix is independent of the lint environment:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m black --check src/disker.py
.venv/bin/python -m flake8 src/disker.py
.venv/bin/shellcheck --shell=sh bin/tool src/inspect-drive.sh
node --check bin/disker.cjs
```

The original script under `archive/` is preserved evidence; it is excluded
from lint and is never executed by CI. Black checks Python 3.8-compatible
syntax at line length 88. Flake8 ignores E203, E501, and W503 to avoid conflicts
with Black's formatting and treatment of long strings. Development packages
are pinned directly; their transitive dependencies are not a frozen lockfile.

The workflow packs the actual npm archive, then runs its `disker --help` using
offline `npx` with a fresh cache and working directory. It also installs that
same archive into a temporary user-owned prefix and invokes the installed
binary. Both routes disable lifecycle scripts. No package is published and
no global system installation is made.

## Container fixture environment

`Dockerfile` runs CPython 3.12 with Bash/dash/sh as UID/GID 10001. Its source
tree is root-owned and its temporary data has a dedicated fixture directory.
The suite opens its own PTYs, so `docker run -it` is unnecessary:

```sh
docker build --pull --tag disker-selftest .
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --read-only --pids-limit 128 \
  --tmpfs /var/tmp/disker-fixtures:rw,nosuid,nodev,noexec,mode=0700,uid=10001,gid=10001,size=128m \
  disker-selftest
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  --read-only --pids-limit 128 \
  --tmpfs /var/tmp/disker-fixtures:rw,nosuid,nodev,noexec,mode=0700,uid=10001,gid=10001,size=128m \
  disker-selftest self-test --section terminal --json
```

These commands expose no host mounts or block devices and grant no privileged
capabilities. The image build needs registry and Debian package access; test
containers have no network. The official `python:3.12.16-slim-bookworm` image
tag fixes the Python version, but its image digest and Debian package versions
are not pinned. Rebuilds may obtain refreshed image layers and packages; this
is not a bit-for-bit reproducible environment.

## CI and verified limits

GitHub Actions is configured for Python 3.8 and 3.12 test jobs, separate Python
3.12 linting, Node 22 packaging, and the container commands above. The selected
matrix interpreter runs the canonical Python entry point. Launcher smoke
tests intentionally exercise their `/usr/bin/python3` route, which can be the
runner's system Python rather than the matrix interpreter. The Docker image
provides that route to its Python 3.12 runtime.

Actions are pinned to full commits verified against their official release
pages: [checkout v7.0.1](https://github.com/actions/checkout/releases/tag/v7.0.1),
[setup-python v7.1.0](https://github.com/actions/setup-python/releases/tag/v7.1.0),
and [setup-node v7.2.0](https://github.com/actions/setup-node/releases/tag/v7.2.0).
The Python image is listed in the
[official Docker image catalog](https://hub.docker.com/_/python).
Workflow token permissions are limited to `contents: read`; checkout does not
persist credentials. There are no publishing, deployment, or secret-dependent
steps.

Docker was unavailable in the authoring environment, so the image has not been
built or run there. Python 3.8 and Node 22 were also unavailable there. A
configured workflow is not a successful GitHub Actions run; inspect its actual
job results after publication before reporting those platforms as verified.
