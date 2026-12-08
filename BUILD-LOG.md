# Build and verification log

## Scope

The original artifact was preserved before source changes. The redesign exceeded
the user's 50% executable-change threshold: the copied shell file became an
isolated compatibility shim, and its Python logic was refactored into the
canonical file with commands, persistence transactions and in-file self-tests.

## Observed sequence

1. Preserved original bytes and SHA-256; reproduced child, sourced, pasted and
   terminal-primary-process paths in disposable PTYs. Exact user incident unknown.
2. Implemented isolated launchers and capsule entry points, structured reports,
   explicit persistence review and rollback, and owned-resource cleanup.
3. Reproduced and fixed a subprocess pipe-error cleanup omission. Reproduced and
   fixed indentation in a signal-test subprocess. Added regression coverage.
4. Made first-ledger directory entries durable before fstab edits. Added source
   ambiguity, automount/symlink path and output-storage refusal cases.
5. Replaced eager per-directory queues with a streaming, depth-limited walk.
   Its negative control failed against the eager walk; the new cases passed.
6. Corrected mounted guest-root permission validation, added owned remounts,
   and aligned persistence previews with execution preflight.
7. Ran the canonical suite, source/launcher static checks and provenance checks.
   See `docs/VALIDATION.md` for counts and the canonical source digest.

8. Published the repository and ran the public Python 3.8/3.12, npm and Docker
   gates. Corrected the release workflow's temporary-directory expression after
   GitHub rejected its job-level context; the corrected workflow passed.
9. Published v1.0.0, verified the downloaded archive checksum and runtime bytes,
   then exercised the public npx URL and an isolated package installation.

## Verification status

[Validation](docs/VALIDATION.md) records local results, public CI jobs, release
checksums and the fresh-cache installation checks. The public GitHub release
contains the installable archive; npm registry publication is separate.

Physical SSD acquisition, real filesystem mounts, real fstab transactions and
cold boots remain outside the executed fixture coverage. No target filesystem
repair, migration, writable mount or reboot was performed.

## Configurable identity candidate — 2026-12-07

- Restored the actual public main before editing; retained the prior release evidence under `docs/validation/v1.0.0*`.
- Separated public identity in `config/brand.json` from technical/storage defaults in `config/defaults.json`; renamed canonical paths without duplicating the implementation.
- Added deterministic static generation, live watching, CI drift detection, and in-file rename tests. Archives are excluded from generation.
- Bound registry publication state to an exact package coordinate so a later rename or version bump cannot inherit the old publication claim.
- Added package-manager-independent launcher discovery and Yarn PnP unpacking.
- Tested repeated archive installation and one-off execution under npm, pnpm, Yarn and Bun. Fixed pnpm12 environment settings, Bun config argument parsing, and temporary-runner cleanup assumptions discovered by those tests.
- Preserved the old storage namespace, original script and historical artwork. The current name is a working candidate pending the final naming decision; no registry publication is asserted.

The current candidate results are in `docs/validation/observed-results.json`. Hosted rename and first npm publication remain external release steps.

GitHub CI also exposed Docker's default `noexec` tmpfs behavior: omitting the option was insufficient for copied launcher tests. The fixture now explicitly uses `exec` while retaining `nosuid,nodev`, an unprivileged UID, no network and no host devices. Branch changes run through the PR workflow; main and version-tag pushes retain their own checks without launching duplicate branch-push jobs.
