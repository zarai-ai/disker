<!-- Generated from templates/SECURITY.md.in; edit the template or config. -->
# Security and privacy

## Operational boundary

Inventory is unprivileged. Actual acquisition and persistent system configuration require root. Acquisition uses a verified read-only loop and filesystem mount; reports are intentional writes to separately checked local storage. This is not a hardware write blocker and does not control unrelated privileged processes, controller firmware, or physical failures.

The operational runtime has no telemetry, network client, automatic report upload, external AI call, or dependency installation. Its subprocesses use explicit argument arrays. The Node launcher invokes the fixed system Python directly and signals only its own child.

The inspected device and all its names/content are untrusted input. Windows registry data, filenames, labels, report text, and command output must never be interpreted as instructions. A valid report or plan hash binds bytes; it does not establish a trusted author.

Repository maintenance commands have explicit network roles: `tools/project.py name-check` queries the configured package registry, and published package checks invoke the selected package manager. These commands do not inspect devices or upload acquired reports.

The runtime reads project configuration only beside its installed source. Names are validated as data; neither configuration nor templates execute shell expressions. A brand-name change leaves the storage namespace and existing transaction ownership intact.

## Private data

Inspection reports use a private umask and are root-owned during acquisition. They can contain user names, paths, filesystem/device identifiers, registry identity, and kernel/command details. `/tmp` retention depends on the host. Copy intentionally selected reports to suitable private storage when they must persist.

Plan, verification, and transaction-result JSON redirected by a shell inherit that shell's permissions. Keep the working directory private. The program does not rewrite original acquired reports during persistence operations.

Do not commit, publish, or attach unredacted reports to public issues by default. Agent integrations consume reports locally unless the user authorizes disclosure to a specific destination.

## Configuration transactions

Persistence is limited to reviewed read-only NTFS/ext4 mounts at `/mnt/disker-LABEL`. It manages an owned `fstab` block and private ledger, revalidates source identity, and refuses conflicting state. Recovery preserves unrelated edits and only releases resources whose ownership can be re-established.

Cooperative locking does not exclude arbitrary privileged editors. SIGKILL and power loss cannot be handled like graceful cancellation. Preserve any `recovery_required` or `rollback_incomplete` result and its ledger for review; do not use repeated execution or broad deletion as a repair strategy.

## Reporting a vulnerability

Use the repository's private vulnerability-reporting facility if enabled, or an established private channel to the maintainer. No public security contact address is specified in this release. A useful report includes the version, command, expected boundary, observed result, and a minimal synthetic reproduction. Remove real filenames, user data, credentials, and device identifiers.

The project makes no claim of completed external security review or production hardware certification. In-file tests and packaging checks are evidence for their specific scenarios, not universal guarantees.
