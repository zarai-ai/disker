<!-- Generated from templates/CONTRIBUTING.md.in; edit the template or config. -->
# Contributing

## Start with the contract

Read `AGENTS.md`, `docs/USAGE.md`, and the source's S1–S7 table. The canonical implementation and its tests live in `src/tool.py`. Keep the preserved original under `archive/` unchanged and keep launchers as transport only.

Describe a change in terms of its observable result, affected section, error behavior, and verification. A new filesystem or persistence mode needs an explicit acquisition/ownership/rollback model; adding its name to an allowlist is insufficient.

## Change identity in one place

Edit the product name in `config/brand.json`; use `config/defaults.json` for runtime, version, and distribution settings. See [configuration](docs/CONFIGURATION.md). Public documents, package metadata, artwork, and the source metadata header are generated from `templates/`. Edit their templates, not generated output.

```sh
python3 -I tools/project.py watch
```

Leave the watcher running while editing, or run `python3 -I tools/project.py sync` once. Before submitting, run `python3 -I tools/project.py check`. The storage namespace is a compatibility contract; do not rename existing ledgers, mount targets, or fstab ownership markers as part of a visual rebrand.

## Run the in-file suite

```sh
./bin/tool self-test --json
./bin/tool self-test --section S3 --json
./bin/tool self-test --section S7 --json
./bin/tool self-test --section terminal --json
python3 -I tools/project.py self-test
python3 -I tools/project.py check
python3 -I tools/package_check.py self-test
```

Use the section that exercises the behavior you changed, then the full suite before a release. Runtime tests use the Python standard library and remain in the canonical file. Each repository maintenance tool keeps its own `self-test` implementation in the same file. Add cases that distinguish a correct implementation from the actual failure being fixed; do not add an external test framework or duplicate operational code in test helpers.

Terminal tests should verify ordinary return to the caller, parseable stdout, bounded readable logs, literal unusual arguments, cancellation, and isolation from unrelated processes. Persistence tests should cover stale verification, modified configuration, replaced source/mount ownership, failed apply, scoped rollback, and interrupted transaction states.

## Verify a package

```sh
npm test
npm pack --dry-run --json
npm pack --ignore-scripts
python3 -I tools/package_check.py --manager npm --archive ./volstow-1.1.0.tgz
```

Inspect the file list before distributing the archive. It should contain the runtime, explicit documentation, manifest, and license. Never package acquired reports, real device inventories, credentials, development caches, or unrelated workspace files.

Repeat the package check with `--manager pnpm`, `--manager yarn`, and `--manager bun` when those managers are installed. The checker keeps installs and caches in a disposable location, verifies repeated installation and payload identity, and runs installed self-tests. Use `--published` only after publication to exercise registry resolution and one-off runners as well. Keep package managers unprivileged; use `volstow --print-launcher` to locate the direct launcher for separately authorized privileged work.

## Integration evidence

Fixture tests and kernel integration answer different questions. Additional integration work should use disposable filesystem images and an isolated Linux host/VM, with observed mount flags, writes, failures, and cleanup recorded. NTFS dirty/hibernated cases, ext4 journal behavior, cold boot, absent devices, and concurrent configuration changes need their own evidence.

Do not describe mocked operations as real mounts or a successful process exit as a completed hardware validation. Record current observed results and unexecuted checks in [Validation](docs/VALIDATION.md).

## Submit a coherent change

Update the relevant CLI help, feature/documentation templates, and Changelog together, then regenerate and check static outputs. Keep errors and JSON contracts explicit. Include the executed commands and results in the review description, plus any remaining environment blocker. No generated private report belongs in a public issue or pull request.

Publishing a GitHub repository or npm version is separate from preparing a package. Release metadata must point to an actual repository and published package, not an expected future URL.
