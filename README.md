# Disker

![Disker — know what is on that drive, and keep it within reach.](assets/disker-hero.svg)

**Know what’s on that drive. Keep it within reach.**

[![CI](https://github.com/zarai-ai/disker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zarai-ai/disker/actions/workflows/ci.yml) · [Download v1.0.0](https://github.com/zarai-ai/disker/releases/tag/v1.0.0)

An old SSD can hold years of work. Disker helps you find the saved files, read Windows version details, and give a useful volume a stable place on your Linux machine.

| Your next step | What Disker gives you |
| --- | --- |
| **See the drive** | Capacity, filesystem, UUID, and current mount information in one inventory. |
| **Find the work** | User profiles, large saved files, Windows version fields, and up to 50 whole-file SHA-256 hashes. |
| **Keep it available** | A persistent read-only NTFS/ext4 mount, applied immediately with a plan you can inspect and roll back. |

## Try it

On Linux with Python 3.8+ and Node.js 22+, run the versioned GitHub release directly:

```sh
npx --yes --package=https://github.com/zarai-ai/disker/releases/download/v1.0.0/disker-inspect-1.0.0.tgz disker --help
```

For the short command at any time, install the same archive and list your drives:

```sh
npm install --global https://github.com/zarai-ai/disker/releases/download/v1.0.0/disker-inspect-1.0.0.tgz
disker inventory
```

The package is **`disker-inspect`**; the command is **`disker`**. Distribution is through GitHub Releases, with no npm dependencies or installation hooks. [Usage](docs/USAGE.md#install-the-npm-archive) covers a user-owned install prefix and local archives.

## Find what’s on the drive

Choose the intended UUID from the inventory. With the [system tools](docs/USAGE.md#requirements) installed, elevate the package's direct launcher:

```sh
disker_package_root="$(npm root --global)/disker-inspect"
sudo "$disker_package_root/bin/tool" inspect --target /dev/disk/by-uuid/YOUR_UUID
```

Inspection prints `REPORT_DIR=…`; read its private report with `sudo`. Start with `summary.txt` for saved-file totals, `windows_evidence.json` for Windows details, and `top_files.csv` for selected files and hashes. `status.json` tells you whether collection completed.

For a faster first pass, add `--hash-count 0`. Use `--verbose` for detailed progress or `--dry-run` to preview the acquisition.

## Keep the volume within reach

Start a mount plan from the inspection report:

```sh
sudo "$disker_package_root/bin/tool" plan --report /tmp/drive-inspect-ACTUAL --label windows > plan.json
```

The [plan → verify → apply workflow](docs/USAGE.md#reviewed-read-only-persistence) creates a stable `/mnt/disker-windows` mount and saves its boot configuration. It works without rebooting and includes scoped rollback. Persistent mounts support NTFS and ext4 on direct disks or partitions.

<details>
<summary>Run a local checkout (no npm required)</summary>

```sh
git clone https://github.com/zarai-ai/disker.git
cd disker
./bin/tool inventory
sudo ./bin/tool inspect --target /dev/disk/by-uuid/YOUR_UUID
```

The checkout also works with local npx:

```sh
npx --yes --package "$PWD" disker inventory --json
```

</details>

## Built for a clear handoff

Reports stay on your machine as JSON, CSV, and readable text. Logs explain what is happening; reports record unavailable evidence and cleanup outcomes. In-file regression tests, terminal tests, and archive-install checks are documented in [Validation](docs/VALIDATION.md).

Inspection and persistent mounts are read-only. NTFS mounts initially use root access; ext4 keeps existing permissions. Windows evidence describes files and the base registry hive; it does not certify bootability or drive health. Writable migration and pooling remain separate planning decisions. [Usage](docs/USAGE.md) covers the operational details.

[Usage](docs/USAGE.md) · [Features](FEATURES.json) · [Theory](THEORY.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

---

**[zarai-ai](https://github.com/zarai-ai)** — Building a better tomorrow, today.<br>
<sub>An “Anti-Intelligence” Production · “Quantum supremacy will be OURS!”</sub><br>
<sub>EchoAI Labs · MIT licensed.</sub>
