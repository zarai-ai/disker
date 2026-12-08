<!-- Generated from templates/docs/USAGE.md.in; edit the template or config. -->
# Usage

## Installation

> The registry release is being prepared. The registry commands below
> are the intended installation interface and are not published yet.

Run on Linux with Python 3.8+ and, for npm-family launchers, Node.js 22+.

```sh
npm install -g volstow
volstow --help
```

| Package manager | Install for continued use | Run once |
| --- | --- | --- |
| npm | `npm install -g volstow` | `npx volstow --help` |
| pnpm | `pnpm add -g volstow` | `pnpm dlx volstow --help` |
| Bun | `bun add -g volstow` | `bunx volstow --help` |
| Yarn Modern | `yarn add volstow`, then `yarn exec volstow --help` | `yarn dlx volstow --help` |

Yarn Modern installs dependencies into a project; it does not use the old `yarn global` interface. Use its project-local command for continued use. The package carries the physical Python files needed by Yarn's Plug'n'Play mode.

The global npm, pnpm, and Bun commands target the manager's configured installation prefix and can be run from any directory, including your home directory. Project installs such as `yarn add` belong in the intended project's root. Repository scripts such as `npm run brand:watch` also belong in a checkout; [Configuration](CONFIGURATION.md#rename-once) shows when to use them and how to select that checkout with `--prefix`.

Install as your ordinary user. If your global prefix is not writable, use your package manager's user-level setup or a Node version manager. Keep package installation and one-off runners unprivileged; elevate the direct launcher only for operations that require root.

Repeating an unversioned installation resolves the registry's current release. To keep a particular release, use an exact version:

```sh
npm install -g volstow@1.1.0
```

### Supported distribution channels

npm, npx, pnpm, Bun, and Yarn use the same npm package. A source checkout is also supported. There is currently no PyPI package or curl installer for Volstow, so `uv tool install` and `uvx` are not supported installation routes. uv normally resolves Python packages through PyPI; curl downloads a URL and has no package-name registry. Availability of a name alone does not provide an installer.

### From a checkout

The direct launcher needs no Node installation:

```sh
git clone https://github.com/zarai-ai/volstow.git
cd volstow
./bin/tool inventory
```

For local package verification, `npx --yes --package "$PWD" volstow --help` runs the checkout through npm. This tests the local package, not public registry availability.

## Quick start

List drives, then inspect the filesystem you want to understand:

```sh
volstow inventory
sudo "$(volstow --print-launcher)" inspect --target /dev/disk/by-uuid/YOUR_UUID
```

Replace `YOUR_UUID` with the intended volume's UUID from the inventory. In a checkout, use `./bin/tool` for inventory and `sudo ./bin/tool` for inspection. For a Yarn project dependency, locate the direct launcher with `sudo "$(yarn exec volstow --print-launcher)"`.

Add `--hash-count 0` for a faster first pass without hashing. Inspection prints `REPORT_DIR=…`; use that actual path to read its private report:

```sh
sudo cat /tmp/drive-inspect-ACTUAL/summary.txt
sudo cat /tmp/drive-inspect-ACTUAL/status.json
```

The summary shows saved-content totals and Windows evidence; status records completion and any issues. To keep the volume mounted at a stable path, continue with [read-only persistence](#reviewed-read-only-persistence).

## Requirements

Volstow runs on Linux with `/usr/bin/python3` 3.8 or newer. The direct `bin/tool` launcher needs a POSIX shell; the optional npm command needs Node.js 22 or newer. The implementation uses the Python standard library.

| Operation | System requirements |
| --- | --- |
| Help and in-file self-test | Python; pseudo-terminal support for terminal tests |
| Inventory and inspection dry-run | `lsblk`, `findmnt` from util-linux |
| Actual inspection | Root; `blkid`, `file`, `losetup`, `mount`, `umount`; usable loop devices and filesystem support |
| NTFS acquisition or persistence | `ntfs-3g` |
| Parsed Windows registry fields | Optional `hivexsh`; the report identifies unavailable parsing |
| Extra observations | Optional `disktype`, `strings`, `smartctl`; `dmesg` access may be restricted |
| Persistence | Root, systemd, `/etc/fstab`, the selected filesystem driver, and the verification tools required by the command |

Install missing system dependencies explicitly using your distribution's packages. Volstow never installs packages during a run. The package contains no runtime npm dependencies, build process, or installation hooks.

## Entry points

```sh
./bin/tool --help
./bin/tool --version
./bin/tool inventory --json
```

`src/inspect-drive.sh` is a compatibility launcher. Operational behavior and its in-file self-tests are in `src/tool.py`. Direct invocation is equivalent:

```sh
/usr/bin/python3 -I src/tool.py inventory --json
```

No subcommand means `inventory`. Logs go to stderr, so inventory JSON can be redirected independently:

```sh
./bin/tool inventory --json > inventory.json
```

Run launchers as commands in a terminal. They isolate their shell state and return an exit status to the calling shell.

## Inventory and target selection

```sh
./bin/tool inventory
./bin/tool inventory --json
./bin/tool inspect --target /dev/disk/by-uuid/ACTUAL_UUID --dry-run
```

Inventory does not require root or create a report directory. Dry-run inventories the device and describes acquisition; it does not probe filesystem signatures, create reports, or mount anything. A successful dry-run is not a verification that a real mount will succeed.

Without `--target`, inspection selects exactly one eligible leaf device sized between **2,700,000,000,000 and 3,600,000,000,000 bytes**. Use explicit `--target` for drives of any size or when more than one candidate exists. All targets receive the same identity and current-use checks.

Use a verified `/dev/disk/by-uuid/…` path where possible. The UUID identifies a filesystem, not a hardware fingerprint; formatting or cloning can change or duplicate identifiers. Volstow rechecks the actual device and signatures.

## Inspect

```sh
sudo ./bin/tool inspect --target /dev/disk/by-uuid/ACTUAL_UUID
sudo ./bin/tool inspect --target /dev/disk/by-uuid/ACTUAL_UUID --hash-count 0
sudo ./bin/tool inspect --target /dev/disk/by-uuid/ACTUAL_UUID --top 40 --hash-count 10 --verbose
```

The installed command can locate its own direct launcher, independently of the package manager's directory layout:

```sh
sudo "$(volstow --print-launcher)" inspect --target /dev/disk/by-uuid/ACTUAL_UUID
```

`--print-launcher` prints one absolute executable path on stdout; lifecycle logs stay on stderr. For a Yarn project dependency, substitute `yarn exec volstow --print-launcher` inside the command substitution. Use a continued installation for privileged work; one-off runner caches may be temporary.

| Option | Meaning |
| --- | --- |
| `--target PATH` | Explicit inventoried block device or UUID symlink |
| `--top N` | Largest eligible files per profile; 1–200, default 20 |
| `--hash-count N` | Whole files to hash from the selected largest-file set; 0–50, default 50 |
| `--hold-mount` | Retain only a completed, verified read-only acquisition mount |
| `--dry-run` | Inventory and preview only |
| `--verbose` | Include detailed command arguments and failure diagnostics |

Legacy environment settings remain available: `TARGET`, `TOP_N`, `HASH_COUNT`, `HOLD_MOUNT=0|1`, and `DEBUG=0|1`. Prefer command-line flags for reviewed commands. A `sudo` configuration may remove environment variables.

Supported acquisition filesystem types are NTFS, ext2, ext3, ext4, XFS, FAT, and exFAT when the host provides the required driver. Device containers, active holders, current mounts, swap, loop aliases, unsupported filesystems, and unreadable visible mount namespaces cause refusal. LVM, RAID, encrypted volumes, and Btrfs multi-device activation are not automated.

The program creates a new read-only loop and verifies its backing identity, source, and kernel mount flags. It does not change the source device's read-only flag. Filesystem recovery is suppressed where an explicit supported option exists. An unrecovered view may be inconsistent.

## Reports

Reports are created under a unique `/tmp/drive-inspect-…` directory, with a private umask and root ownership during inspection. Preflight checks that report storage is separate from the selected source. The actual location is printed as `REPORT_DIR=…`; `/tmp` retention follows the host's policy.

| File | Use |
| --- | --- |
| `status.json`, `status.txt` | Final exit, stage, issues, and completion state |
| `devices.json`, `devices.txt` | Device inventory, selection, probes, UUID checks, capacity, and observed write counters |
| `mount_verification.json` | Acquisition loop, source identity, requested and observed flags, retained-mount and cleanup state |
| `windows_evidence.json` | Windows artifacts, base-hive fields, method, and interpretation limits |
| `users_summary.json` | Profile/content candidates, location-based classifications, skipped entries, and scan errors |
| `top_files.csv` | Selected file metadata, encoded path bytes, SHA-256 values, and explicit hash status |
| `summary.txt` | Compact content totals and Windows assessment |
| `health.json` | Optional SMART query results; no self-test or surface scan |
| `metrics.json` | Actual command/stage durations and bytes hashed; not a calibrated drive benchmark |
| `kernel_messages.txt` | Bounded relevant kernel messages when available |
| `decision_matrix.json` | Options and prerequisites for a later migration/pooling decision |
| `run.log`, `mount.log`, `raw/` | Operational and command evidence |
| `README.txt` | The run's interpretation and sharing instructions |

A report may be partial. Read its status before interpreting missing fields. Report files contain private filenames, paths, identifiers, and possibly registry details. Nothing is transmitted automatically. Share only the files and information you intentionally select.

With `--hold-mount`, use `mount_verification.json` to identify the retained mount and loop. Do not guess a loop number or unmount an unrelated path. Verify current ownership before any manual cleanup. Normal inspection cleans up its owned resources; an unverified cleanup produces a nonzero status.

## Reviewed read-only persistence

Persistence currently supports **NTFS and ext4 on direct disk or partition devices only**, at a new `/mnt/disker-LABEL` target. The label is 1–32 lowercase letters, digits, or hyphens and starts with a letter or digit. It does not replace `/home`, pool filesystems, move data, or change the drive to writable use.

Commands below use the installed command to locate its direct launcher. From a checkout, replace `sudo "$(volstow --print-launcher)"` with `sudo ./bin/tool`. Replace the report path with the actual completed inspection report. Redirect outputs into your working directory; the unprivileged shell creates these files, and logs remain on stderr. Persistence commands consume the acquired reports without rewriting them.

### 1. Create and review the plan

```sh
sudo "$(volstow --print-launcher)" plan --report /tmp/drive-inspect-ACTUAL --label windows > plan.json
cat plan.json
```

Review the filesystem UUID and type, recorded size, `/mnt/disker-windows` target, read-only mode, evidence hashes, and `sha256`. The digest binds confirmation to the exact plan. It is not a digital signature or a substitute for inspecting those fields.

### 2. Reverify against the current machine

```sh
sudo "$(volstow --print-launcher)" verify --report /tmp/drive-inspect-ACTUAL --plan ./plan.json > verification.json
cat verification.json
```

Verification records the plan digest, current device identity, and `/etc/fstab` digest. Review it independently. Regenerating or changing the plan requires a fresh review and verification.

### 3. Preview and apply the exact reviewed plan

Copy the complete SHA-256 from the plan you reviewed into `REVIEWED_PLAN_SHA256` below. This explicit digest keeps approval tied to that plan.

```sh
sudo "$(volstow --print-launcher)" apply --report /tmp/drive-inspect-ACTUAL --plan ./plan.json --verification ./verification.json --confirm REVIEWED_PLAN_SHA256 --dry-run > apply-preview.json
cat apply-preview.json
sudo "$(volstow --print-launcher)" apply --report /tmp/drive-inspect-ACTUAL --plan ./plan.json --verification ./verification.json --confirm REVIEWED_PLAN_SHA256 > transaction-result.json
cat transaction-result.json
```

Dry-run performs the same nonmutating preflight as the real command. Its JSON `operation` identifies the next action: `apply`, `remount`, `noop`, or `rollback`.

The command rechecks the source and refuses conflicting state or a changed `fstab` since verification. It manages one uniquely marked `fstab` block and a private transaction record under `/var/lib/disker/`. It preserves a prior-file backup, reloads systemd, mounts the selected target, and verifies the result. No reboot is required to apply the mount.

The options include `ro,nosuid,nodev,noexec,nofail`, plus NTFS `norecover,no_def_opts` or ext4 `noload`; both dump and fsck fields are `0`. These are optional standalone data mounts. A future service that requires their contents needs its own mount dependency; `nofail` alone does not provide one.

The initial NTFS FUSE mount is accessible to root; use `sudo` to read it. A normal-user/ACL access policy is a separate choice. Existing ext4 POSIX permissions stay in force, and ownership is preserved. These read-only, non-executable mounts serve as data access paths; writable Linux home directories need a separate migration plan.

Repeating a successful apply is a no-op when its owned configuration and current mount remain valid. If the mount is inactive and the original host target is still trusted and empty, apply remounts it without rewriting `fstab` and returns `remounted: true`. A failed remount preserves the existing configuration and backup; incomplete cleanup records `recovery_required`. A `recovered` or `rolled_back` transaction ledger remains refused pending review.

### 4. Roll back the owned configuration

```sh
sudo "$(volstow --print-launcher)" rollback --report /tmp/drive-inspect-ACTUAL --plan ./plan.json --confirm REVIEWED_PLAN_SHA256 --dry-run > rollback-preview.json
cat rollback-preview.json
sudo "$(volstow --print-launcher)" rollback --report /tmp/drive-inspect-ACTUAL --plan ./plan.json --confirm REVIEWED_PLAN_SHA256 > rollback-result.json
```

Rollback is scoped to the plan's owned block and freshly verified source/target. After a reboot or remount, explicit reviewed rollback may accept a new mount ID only when the reviewed UUID, type, size, target, and read-only flags still match. Automatic failed-apply recovery uses the captured mount identity when available. Neither operation overwrites unrelated edits or deletes source data. Uncertain ownership, partial recovery, and external changes require review; preserve the result and transaction record rather than repeating commands blindly.

If the source is genuinely absent and the target is inactive, reviewed rollback may remove the owned configuration. An ambiguous or unreadable signature is not treated as absence.

Branding changes preserve the storage namespace `disker`. Existing targets, plan digests, ledger files, and owned fstab markers keep their meaning. See [configuration](CONFIGURATION.md) before changing technical storage settings.

## Windows and saved-file interpretation

`Windows/`, a `SOFTWARE` hive, and boot artifacts support an installation-evidence assessment. They do not prove bootability or completeness. The EFI System Partition and BCD may live on a different partition. `hiberfil.sys` alone does not establish active hibernation.

Registry fields come from the base hive through read-only `hivexsh` when available. Transaction logs are not replayed. Dirty/incomplete hive sequences and unavailable parsing matter. `ProductName` alone is insufficient to identify modern Windows releases; retain build, revision, edition, and installation type. A string-scanning fallback is explicitly heuristic and unattributed.

Profiles under `Users`, `Windows.old/Users`, and `home`, plus selected non-OS root entries, are inventory scopes. Location-based classifications are candidates, not proof of file authorship. Cloud-only content, alternate streams, and skipped symlink/junction targets are outside the inventory. Allocated totals count paths and may double-count shared storage; they are not exact physical disk usage.

## Self-tests and exits

```sh
./bin/tool self-test --json
./bin/tool self-test --section S3 --json
./bin/tool self-test --section terminal --json
npm test
```

Sections are `all`, `S1` through `S7`, and `terminal`. Runtime test logic lives inside `src/tool.py` and uses standard-library fixtures and pseudo-terminals. Repository maintenance tools carry their own `self-test` commands; see [the test guide](../tests/README.md). Tests do not establish real hardware-mount coverage.

| Exit | Meaning |
| --- | --- |
| 0 | Requested action completed within its stated scope |
| 10 | No unique or valid selected target |
| 11 | Mount or read-only verification failed |
| 12 | Missing tool, unavailable/invalid parsing, or missing/invalid installed project configuration |
| 13 | Invalid invocation, runtime settings, platform, or privilege |
| 14 | Incomplete reads or another collection error |
| 15 | Cleanup or transaction recovery incomplete |
| 16 | Unsuitable/in-use target or observed source writes |
| 17 | Persistence review or state conflict |
| 18 | Apply failed and recovery completed |
| 19 | One or more in-file self-tests failed |
| 129 / 130 / 143 | Hangup / interrupted / terminated |
| 141 | Output consumer closed its pipe |

The Node transport also returns 12 for invalid package metadata. It can additionally return 2 for an unsupported platform, 126 for a launch failure, or 127 for a missing interpreter. Always pair an exit code with its logs and structured result. SIGKILL, power loss, other privileged writers, and physical-device faults are outside graceful-cleanup guarantees.
