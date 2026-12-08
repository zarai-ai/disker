<!-- Generated from templates/THEORY.md.in; edit the template or config. -->
# Theory and interpretation

Volstow separates four questions: **which device is this, what can be read from it, what does that evidence establish, and what persistent change was actually reviewed?** Each answer has a different evidence requirement.

## 1. Device identity precedes filesystem interpretation

A size near 3 TB proposes a candidate. It does not establish that the device is NTFS, contains Windows, or is the intended source. Volstow combines block inventory, major/minor identity, filesystem probes, UUID resolution, current mounts, and holder checks before acquisition.

`UUID=` is a filesystem identifier; it is not a physical-drive fingerprint. Cloning may duplicate it, and reformatting may replace it. A saved report therefore cannot replace current-device checks. See [mount identifiers](https://man7.org/linux/man-pages/man8/mount.8.html) and [blkid](https://man7.org/linux/man-pages/man8/blkid.8.html).

## 2. Read-only is an access-path property

Inspection opens the filesystem through a newly allocated read-only loop device and then requests `ro,nosuid,nodev,noexec`. It verifies the loop's backing source and the resulting kernel mount flags. The original device's read-only setting is unchanged, so unrelated system users are not silently reconfigured.

Some journaled filesystems can replay recovery work during a nominally read-only mount. The implementation adds the appropriate supported no-recovery option: NTFS `norecover`, ext3/ext4 `noload`, and XFS `norecovery`. Skipping recovery can produce an inconsistent or older view; refusal or incomplete reads are meaningful results. See the [ext4 documentation](https://docs.kernel.org/admin-guide/ext4.html), [XFS documentation](https://docs.kernel.org/admin-guide/xfs.html), and [NTFS-3G manual](https://github.com/tuxera/ntfs-3g/wiki/Manual).

This protects the acquisition route. It is not a hardware write blocker and does not stop another privileged process, controller firmware, or the drive itself from changing state. Device counters provide observations, not a universal proof that no write occurred.

Reports are written to separately checked storage. Their creation is an intentional local write even though the inspected source is acquired read-only.

## 3. Windows evidence has several levels

| Observation | Supported interpretation | Does not establish |
| --- | --- | --- |
| `Windows/` directory | A Windows-shaped directory tree exists | A complete or bootable installation |
| Valid `SOFTWARE` hive header and fields | Base-hive registry evidence is readable | Latest state after transaction-log replay |
| Loader or BCD artifacts | Boot-related files are present on this target | Successful firmware or OS startup |
| No BCD on this target | BCD was not found in the inspected locations | Absence of Windows or a separate system partition |
| `hiberfil.sys` | A file with that role/name exists | Active hibernation at acquisition time |
| UTF-16 string matches | A heuristic clue exists in hive bytes | A value attributed to the requested registry key |

The UEFI system partition is separate from the Windows partition in standard Windows layouts. Inspecting one partition cannot establish the contents or configuration of the other. See [Microsoft's UEFI/GPT partition documentation](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/configure-uefigpt-based-hard-drive-partitions).

Volstow reads the base hive using `hivexsh` without write mode. It does not replay registry transaction logs. The report's `version_verified` field describes successful extraction of the required base-hive identity fields; it does not certify bootability or transactional freshness. Preserve build number, revision, edition, and installation type alongside the raw product name. Do not infer the marketed Windows version from `ProductName` alone. See [hivexsh](https://libguestfs.org/hivexsh.1.html) and the current [Windows release information](https://learn.microsoft.com/en-us/windows/release-health/).

## 4. File totals and hashes answer different questions

The inventory groups regular files by location. `Users`, `Windows.old/Users`, and `home` are profile candidates; application-state locations are classified separately. Location does not establish authorship, importance, or whether a file is recoverable in an application.

Logical size is the byte length exposed by the filesystem. Allocated path totals sum per-path allocation and can double-count hardlinks or shared extents. They are not an exact physical-usage measurement. Cloud placeholders may expose metadata without locally available contents; alternate streams and skipped symlink/junction targets are outside content acquisition.

Directory traversal processes one entry at a time instead of queuing every filename in a large directory. It caps traversal at 128 directory levels, reports any skipped subtree as partial evidence, and closes directory handles on errors and interruptions. Requested summary dictionaries still grow with the number of output groups; this is not a constant-memory claim for the complete report.

A full-file SHA-256 is emitted only after the selected file has been completely read and its identity/metadata checks succeed. Hashing up to 50 large eligible files creates reusable comparison evidence. It does not hash every file, detect all drive defects, or prove future readability. Missing or skipped hashes remain explicit.

Throughput in `metrics.json` describes the actual sampled workload. Caching, file layout, source state, and system load affect it; it is not a controlled disk-performance benchmark.

## 5. Persistence is a separate transaction

The plan binds source identity, target path, mode, and acquired evidence hashes into canonical JSON plus a SHA-256 digest. Confirmation binds the CLI invocation to those reviewed bytes. Because the digest is not signed, it provides no independent author authentication: an actor able to replace both a plan and its digest can create a different self-consistent plan.

Verification checks current state and records the `fstab` digest. Apply consumes that record, rechecks its prerequisites, and manages one marked block. It maintains a private transaction ledger and prior-file backup so that recovery can distinguish its own changes from unrelated edits.

Automatic failed-apply recovery uses the captured mount identity where available. Explicit reviewed rollback can accept a fresh mount identity after a reboot only after rechecking the reviewed source and target. It refuses replacement sources and modified owned blocks. A cooperative lock cannot prevent arbitrary privileged editors or make power loss and SIGKILL graceful.

The first release persists optional NTFS/ext4 data mounts read-only, with dump/fsck fields `0 0`. Automatic filesystem repair would contradict this mode. `nofail` permits boot to continue without waiting for the optional mount; it is not a dependency for a service or relocated home directory. See [systemd.mount](https://www.freedesktop.org/software/systemd/man/latest/systemd.mount.html) and [fstab](https://man7.org/linux/man-pages/man5/fstab.5.html).

## 6. Pooling is a future design decision

| Approach | Useful property | Binding constraint |
| --- | --- | --- |
| Bind selected directories | Preserves a chosen path with little indirection | Each directory still has one backing filesystem |
| Per-user binds plus reviewed copy policy | Allows controlled migration | Writers, metadata, copy verification, and source removal need a deliberate policy |
| mergerfs pool | Presents one namespace over existing branches | Each file remains on one branch; placement and reserve rules need workload testing |

Pooling does not make one file span independent branches. A large or growing file must fit on a suitable branch; concurrent writers, quotas, placement rules, and reserves can still produce `ENOSPC`. `minfreespace` influences branch selection and is not a promise that future growth will fit. See [mergerfs minfreespace](https://trapexit.github.io/mergerfs/latest/config/minfreespace/) and [compatibility](https://trapexit.github.io/mergerfs/latest/faq/compatibility_and_integration/).

Volstow emits a decision matrix and dormant examples. It does not deploy a writable pool, migrate `/home`, or replace the necessary metadata, application, and failure-mode checks.

## 7. Terminal lifetime belongs to the caller

Executing a child process and sourcing shell text are different operations. The compatibility launchers isolate shell options, traps, environment changes, and interpreter replacement inside a subshell. They refuse ordinary sourcing without calling `exit` in the caller. The Node transport starts one Python child without shell evaluation and forwards signals only to that child.

The runtime does not alter terminal modes. It emits ordinary timestamped lines and escapes control characters in labels and filenames. Cleanup tracks resources created by the current operation; it does not signal the terminal session or its process group. The in-file pseudo-terminal tests observe shell survival and a subsequent command, rather than treating a zero exit code as proof of terminal safety. See the [Bash execution environment](https://www.gnu.org/software/bash/manual/html_node/Command-Execution-Environment.html).

A terminal emulator can be configured to close its window when its primary process ends. The tool cannot override that policy, recover from uncatchable termination, or establish the cause of an earlier window closure without launch-path evidence. [Forensics](docs/FORENSICS.md) separates the observed reproduction from those unresolved conditions.

## 8. Product identity and storage identity have different lifetimes

A visible name can change without relocating a user's mounted data. `config/brand.json` supplies the display name; `config/defaults.json` supplies the storage namespace and runtime/distribution defaults. One resolver derives the command, package name, and repository from the brand. Runtime presentation reads the installed configuration directly, while static documentation and metadata are regenerated from templates.

The namespace `disker` deliberately stays independent of the current product name. It identifies existing mount targets, fstab ownership markers, and transaction records. Renaming those as a cosmetic change would orphan recovery state or invalidate reviewed plans. A storage-protocol migration is therefore separate from a rebrand.

A file watcher can regenerate a checkout after a configuration edit; it cannot rename an installed executable or publish a registry release. Generated-file checks and a single-field rename regression verify the local contract. See [configuration](docs/CONFIGURATION.md) for the exact edit, synchronization, and publication boundaries.
