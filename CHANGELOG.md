# Changelog

## 1.0.0 — 2026-12-03

### Added

- Default unprivileged inventory, JSON output, explicit target selection, and inspection dry-run.
- Read-only acquisition with source and mount verification, Windows base-hive evidence, saved-content inventory, selected whole-file SHA-256 hashes, and private local reports.
- Plain timestamped progress logs, explicit exit codes, measured command/stage metrics, and owned-resource cleanup.
- Separate plan, verify, apply, and rollback commands for reviewed read-only NTFS/ext4 persistence.
- Digest-bound plans, current-state verification, scoped `fstab` changes, and durable transaction recovery records.
- In-file S1–S7 tests and pseudo-terminal checks.
- POSIX direct/compatibility launchers and a dependency-free npm `disker` launcher in the `disker-inspect` package.
- Operator, architecture, interpretation, agent-integration, security, and contribution documentation.
- Remounting an inactive owned volume without rewriting its saved configuration.
- Persistence previews that use the same preflight as execution and identify apply, remount, no-op, or rollback.
- A custom Disker visual identity and installable GitHub release archives.

### Fixed before publication

- Reapplying a verified mount now accepts NTFS synthetic permissions and foreign ext4 ownership while checking the host mountpoint ancestors and actual source.
- A signal-test fixture now publishes its completed PID atomically, eliminating a startup race.

### Release boundaries

The original script is preserved under `archive/`. Writable migration and pooling remain decision aids, not automated actions. Windows bootability and physical-drive health are not certified by the reports. The public CI passed the Python 3.8/3.12 suites, package checks and unprivileged Docker harness. Real hardware mounts and cold boots remain outside this fixture coverage. The versioned npm archive is available through GitHub Releases; no npm registry publication is claimed.
