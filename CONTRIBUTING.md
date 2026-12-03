# Contributing

## Start with the contract

Read `AGENTS.md`, `docs/USAGE.md`, and the source's S1–S7 table. The canonical implementation and its tests live in `src/disker.py`. Keep the preserved original under `archive/` unchanged and keep launchers as transport only.

Describe a change in terms of its observable result, affected section, error behavior, and verification. A new filesystem or persistence mode needs an explicit acquisition/ownership/rollback model; adding its name to an allowlist is insufficient.

## Run the in-file suite

```sh
./bin/tool self-test --json
./bin/tool self-test --section S3 --json
./bin/tool self-test --section S7 --json
./bin/tool self-test --section terminal --json
```

Use the section that exercises the behavior you changed, then the full suite before a release. Tests use the Python standard library and remain in the canonical file. Add cases that distinguish a correct implementation from the actual failure being fixed; do not add an external test framework or duplicate operational code in test helpers.

Terminal tests should verify ordinary return to the caller, parseable stdout, bounded readable logs, literal unusual arguments, cancellation, and isolation from unrelated processes. Persistence tests should cover stale verification, modified configuration, replaced source/mount ownership, failed apply, scoped rollback, and interrupted transaction states.

## Verify a package

```sh
npm test
npm pack --dry-run --json
npm pack --ignore-scripts
```

Inspect the file list before distributing the archive. It should contain the runtime, explicit documentation, manifest, and license. Never package acquired reports, real device inventories, credentials, development caches, or unrelated workspace files.

Exercise the actual package with local `npx --package /absolute/path disker` and by installing the archive into a disposable user-owned prefix. Check argument boundaries, child exit propagation, signal handling, and the installed command. npm runs as the ordinary user; privileged operation uses the direct launcher.

## Integration evidence

Fixture tests and kernel integration answer different questions. Additional integration work should use disposable filesystem images and an isolated Linux host/VM, with observed mount flags, writes, failures, and cleanup recorded. NTFS dirty/hibernated cases, ext4 journal behavior, cold boot, absent devices, and concurrent configuration changes need their own evidence.

Do not describe mocked operations as real mounts or a successful process exit as a completed hardware validation. The development environment used for the initial release did not execute real hardware mounts or Docker integration.

## Submit a coherent change

Update the relevant CLI help, `FEATURES.json`, Usage, Theory, Architecture, and Changelog together. Keep errors and JSON contracts explicit. Include the executed commands and results in the review description, plus any remaining environment blocker. No generated private report belongs in a public issue or pull request.

Publishing a GitHub repository or npm version is separate from preparing a package. Release metadata must point to an actual repository and published package, not an expected future URL.
