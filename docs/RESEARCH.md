<!-- Generated from templates/docs/RESEARCH.md.in; edit the template or config. -->
# Research applied to Volstow

The implementation uses primary manuals to turn requirements into explicit
guards. These sources inform behavior; they are not a substitute for the
recorded tests or for inspecting the actual user's hardware. Research was checked
during the 2026-12-02 release preparation (America/Los_Angeles).

| Source | Applied decision |
| --- | --- |
| [GNU Bash manual](https://www.gnu.org/software/bash/manual/bash.html) | `source` evaluates in the current shell and `exec` replaces that shell. The shims isolate options, traps, environment, exits and exec inside a subshell. PTY tests distinguish parent survival from primary-process EOF. |
| [blkid(8)](https://man7.org/linux/man-pages/man8/blkid.8.html) | Probe explicitly with `-p -c /dev/null -o export`. Preserve ambiguous/unavailable results, check UUID links, and recheck visible UUID uniqueness before persistence. Exit 2 can also mean unavailable information; error output or a still-present UUID link must not be treated as proved device absence. |
| [losetup(8)](https://man7.org/linux/man-pages/man8/losetup.8.html) | Allocate a new read-only acquisition loop, preserve logical sector size, verify backing identity, and detach only an owned mapping. The source device's read-only flag is never toggled. |
| [ext4 kernel documentation](https://docs.kernel.org/admin-guide/ext4.html) | A nominal `ro` mount can replay the journal. Inspection and read-only persistence use `noload`; the reports qualify the resulting unrecovered view. |
| [XFS kernel documentation](https://docs.kernel.org/admin-guide/xfs.html) | Supported XFS acquisition requests `ro,norecovery`; no repair path is offered. |
| [NTFS-3G manual](https://github.com/tuxera/ntfs-3g/wiki/Manual) | Use NTFS-3G explicitly with `ro,norecover,no_def_opts`. Avoid recovery, hibernation removal and permissive implicit FUSE options. Normal-user access remains a reviewed policy. |
| [NTFS-3G extended attributes](https://github.com/tuxera/ntfs-3g/wiki/Using-Extended-Attributes) | Interpret `system.ntfs_attrib` in native byte order; do not hash offline/reparse/recall candidates as ordinary local content. |
| [hivexsh](https://libguestfs.org/hivexsh.1.html) | Read the base SOFTWARE hive without `-w` or unsafe heuristic mode. Only requested values are retained; fallback strings stay unattributed clues. |
| [Microsoft UEFI/GPT layout](https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/configure-uefigpt-based-hard-drive-partitions) | BCD/EFI artifacts may live on a separate system partition. Missing BCD on the selected partition does not establish absence of Windows. |
| [systemd.mount](https://www.freedesktop.org/software/systemd/man/latest/systemd.mount.html) and [fstab(5)](https://man7.org/linux/man-pages/man5/fstab.5.html) | A reviewed UUID entry persists across boots and can be loaded live. Optional `nofail` data mounts need separate consumer dependencies; it is not a universal home-storage recommendation. Dump/check fields are `0 0` for this read-only workflow. |
| [fsync(2)](https://man7.org/linux/man-pages/man2/fsync.2.html) and [rename(2)](https://man7.org/linux/man-pages/man2/rename.2.html) | Synchronize ledger contents and new directory entries before configuration edits. Atomic replacement preserves file metadata and checks expected bytes; cooperative locking does not control arbitrary privileged writers. |
| [mergerfs minfreespace](https://trapexit.github.io/mergerfs/latest/config/minfreespace/) | A file stays on a single branch. Free-space reserves affect placement and reduce risk, but do not guarantee that growing downloads avoid `ENOSPC`. The tool emits choices rather than deploying a writable pool. |
| [npm exec](https://docs.npmjs.com/cli/v12/commands/npm-exec/) and [package.json](https://docs.npmjs.com/cli/v12/configuring-npm/package-json/) | Expose a single `volstow` bin, use an explicit package file allowlist, keep runtime dependencies and install hooks absent, and test local npx and tarball installation. |
| [Node child processes](https://nodejs.org/api/child_process.html) and [Python isolated mode](https://docs.python.org/3/using/cmdline.html#cmdoption-I) | Spawn Python with an argument array, `shell:false`, and `-I`; forward signals only to the child owned by the launcher. |

The screenshot's suggested UUID-based `fstab` approach is conventional, but its
description of a filesystem UUID as a hardware fingerprint is inaccurate. Its
blanket recommendation of `nofail` for every secondary disk also omits consumer
dependencies. Volstow preserves the useful UUID/live-mount workflow while making
those conditions explicit.

## Identity and distribution

Checked during the December 2026 identity and registry release work. Configuration separates presentation from existing storage records; this is a project compatibility decision, not a package-manager feature.

| Primary source | Applied decision |
| --- | --- |
| [npm package name](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#name) | Research the exact registry name before selecting a public identity. Derive manifest name and single bin from the same configuration; do not make registry installation depend on a GitHub asset URL. |
| [Yarn manifest](https://yarnpkg.com/configuration/manifest#preferUnplugged) | Set `preferUnplugged: true` so the external Python interpreter can open its real installed source and bundled configuration. |
| [Yarn dlx](https://yarnpkg.com/cli/dlx) and [migration guide](https://yarnpkg.com/migration/guide) | Document Modern Yarn temporary execution and project installs; do not present the removed global command as current. |
| [pnpm dlx](https://pnpm.io/10.x/cli/dlx) | Keep the one-off package name identical to the executable; test the installed runtime and configuration, not only package-manager exit status. |
| [Bun add](https://bun.com/docs/pm/cli/add#global) and [bunx](https://bun.com/docs/pm/bunx) | Support global installation and one-off execution. The Node shebang still requires Node; Bun is an installer here, not a replacement runtime. |
| [npm trusted publishers](https://docs.npmjs.com/trusted-publishers/) | Future release automation uses repository-bound OIDC after the first authenticated publication and package-level trust configuration. A workflow file alone is not registry authorization. |
