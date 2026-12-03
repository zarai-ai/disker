# Disker

![Disker — know what is on that drive, and keep it within reach.](assets/disker-hero.svg)

**Know what’s on that drive. Keep it within reach.**

An old SSD can hold years of work. Disker helps you find the saved files, read Windows version details, and give a useful volume a stable place on your Linux machine.

| Your next step | What Disker gives you |
| --- | --- |
| **See the drive** | Capacity, filesystem, UUID, and current mount information in one inventory. |
| **Find the work** | User profiles, large saved files, Windows version fields, and up to 50 whole-file SHA-256 hashes. |
| **Keep it available** | A persistent read-only NTFS/ext4 mount, applied immediately with a plan you can inspect and roll back. |

## Start with the drive

On Linux with Python 3.8+ and the [system tools](docs/USAGE.md#requirements), run straight from the checkout:

```sh
git clone https://github.com/zarai-ai/disker.git
cd disker
./bin/tool inventory
sudo ./bin/tool inspect --target /dev/disk/by-uuid/YOUR_UUID
```

Replace `YOUR_UUID` with the intended volume’s UUID from the inventory. Inspection prints `REPORT_DIR=…`; read its private report with `sudo`. Start with `summary.txt` for saved-file totals, `windows_evidence.json` for Windows details, and `top_files.csv` for selected files and hashes. `status.json` tells you whether collection completed.

For a faster first pass, add `--hash-count 0`. Use `--verbose` for detailed progress or `--dry-run` to preview the acquisition.

## Keep the volume within reach

Start a mount plan from the inspection report:

```sh
sudo ./bin/tool plan --report /tmp/drive-inspect-ACTUAL --label windows > plan.json
```

The [plan → verify → apply workflow](docs/USAGE.md#reviewed-read-only-persistence) creates a stable `/mnt/disker-windows` mount and saves its boot configuration. It works without rebooting and includes scoped rollback. Persistent mounts support NTFS and ext4 on direct disks or partitions.

## Use the `disker` command

Use the local checkout through npx with Node.js 22+:

```sh
npx --yes --package "$PWD" disker inventory --json
```

Or install the downloaded package archive:

```sh
npm install --global ./disker-inspect-1.0.0.tgz
disker inventory
disker self-test --json
```

For an installed package, use its direct launcher for operations that need root:

```sh
disker_package_root="$(npm root --global)/disker-inspect"
sudo "$disker_package_root/bin/tool" inspect --target /dev/disk/by-uuid/YOUR_UUID
```

The package is **`disker-inspect`**; the command is **`disker`**. Registry publication is pending, so use the local checkout or archive above. There are no npm dependencies or installation hooks.

## Built for a clear handoff

Reports stay on your machine as JSON, CSV, and readable text. Logs explain what is happening; reports record unavailable evidence and cleanup outcomes. In-file regression tests, terminal tests, and archive-install checks are documented in [Validation](docs/VALIDATION.md).

Inspection and persistent mounts are read-only. NTFS mounts initially use root access; ext4 keeps existing permissions. Windows evidence describes files and the base registry hive; it does not certify bootability or drive health. Writable migration and pooling remain separate planning decisions. [Usage](docs/USAGE.md) covers the operational details.

[Usage](docs/USAGE.md) · [Features](FEATURES.json) · [Theory](THEORY.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

---

**[zarai-ai](https://github.com/zarai-ai)** — Building a better tomorrow, today.<br>
<sub>An “Anti-Intelligence” Production · “Quantum supremacy will be OURS!”</sub><br>
<sub>EchoAI Labs · MIT licensed.</sub>
