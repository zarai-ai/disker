<!-- Generated from templates/docs/VALIDATION.md.in; edit the template or config. -->
# Verification record

This page distinguishes current candidate checks from historical release evidence. No private drive report is committed.

## Current candidate: Volstow 1.1.0

Run the exact current checks:

```sh
python3 tools/project.py check
python3 tools/project.py self-test
./bin/tool self-test --json
python3 tools/package_check.py self-test
```

The runtime suite includes the existing filesystem, persistence, and terminal fixtures plus configuration and rename regressions. The project suite changes only the public name in a temporary checkout and checks runtime output, package identity, documentation, artwork, archive preservation, and a second synchronization that writes nothing.

Package-manager verification installs the same packed release twice, then compares the actual installed Python runtime, launchers and configuration. It checks help, version, launcher discovery and the in-file tests. npm runs the complete runtime suite; the other managers run S1. Yarn uses its default PnP layout, with the package explicitly unpacked for Python.

Local archive installation and public registry resolution are different checks. `tools/package_check.py --published` exercises the exact registry version in fresh temporary cache/prefix directories. A local archive test does not prove that a registry publication exists. Current observed results are recorded in [candidate results](validation/observed-results.json).

## Continuous checks

CI verifies generated-file agreement before running a generator, executes in-file suites on Python 3.8 and 3.12, lints Python and launchers, tests npm/pnpm/Yarn/Bun installation, and runs the containerized terminal fixtures. The container has no host-device passthrough or network access.

The checked-in workflow describes the gates; its execution status is available in [GitHub Actions](https://github.com/zarai-ai/volstow/actions/workflows/ci.yml). Only recorded successful runs establish that a particular candidate passed them.

## Historical release

[v1.0.0 verification](validation/v1.0.0.md) and its [machine-readable results](validation/v1.0.0-results.json) retain the actual earlier package names, commit IDs, commands, URLs and checksums. They are historical evidence and are deliberately not rebranded.

The archived original remains at `archive/inspect-drive.original.sh`, with SHA-256 `a82cadfb41f74cc7dae30246af4d3e1b90bf744a16026ef5f2a681640a4d1203`.

## Integration boundary

Fixture and PTY tests do not establish physical SSD acquisition, a real filesystem mount, a real `/etc/fstab` transaction, or cold-boot behavior. Those require the disposable hardware/VM checks listed in [remaining work](../TODOs.md). The original GUI-terminal incident remains unattributed beyond the reproduced shell-exit mechanisms documented in [Forensics](FORENSICS.md).
