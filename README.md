<!-- Generated from templates/README.md.in; edit the template or config. -->
# Volstow

![Volstow — Know what’s on that drive. Keep it within reach.](assets/hero.svg)

**Know what’s on that drive. Keep it within reach.**

[![CI](https://github.com/zarai-ai/volstow/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zarai-ai/volstow/actions/workflows/ci.yml) · [Usage](docs/USAGE.md) · [Releases](https://github.com/zarai-ai/volstow/releases)

An old SSD can hold years of work. Volstow finds the saved files, reads Windows version details, and gives a useful volume a stable place on your Linux machine.

| Your next step | What you get |
| --- | --- |
| **See the drive** | Capacity, filesystem, UUID, and current mounts in one inventory. |
| **Find the work** | User profiles, large saved files, Windows evidence, and selected whole-file hashes. |
| **Keep it available** | A persistent read-only NTFS/ext4 mount, applied without a reboot and backed by scoped rollback. |

## Install

> The registry release is being prepared. The registry commands below
> are the intended installation interface and are not published yet.

Linux · Python 3.8+ · Node.js 22+ for npm-family launchers

```sh
npm install -g volstow
volstow inventory
```

| Package manager | Install or run |
| --- | --- |
| npm | `npm install -g volstow` |
| pnpm | `pnpm add -g volstow` |
| Bun | `bun add -g volstow` |
| Yarn Modern | `yarn dlx volstow --help` |

Try it without a global install: **`npx volstow --help`**. The [installation guide](docs/USAGE.md#installation) covers all launchers, pinned versions, and a checkout with no Node requirement.

## Find what’s on the drive

Choose the intended UUID from the inventory, then run:

```sh
sudo "$(volstow --print-launcher)" inspect --target /dev/disk/by-uuid/YOUR_UUID
```

Inspection prints `REPORT_DIR=…`. Start with `summary.txt` for saved-file totals, `windows_evidence.json` for Windows details, and `top_files.csv` for large files and hashes. `status.json` records whether collection completed. Add `--hash-count 0` for a faster first pass, or `--dry-run` for a preview.

## Keep the volume within reach

```sh
sudo "$(volstow --print-launcher)" plan --report /tmp/drive-inspect-ACTUAL --label windows > plan.json
```

The [plan → verify → apply workflow](docs/USAGE.md#reviewed-read-only-persistence) saves a UUID-based boot mount and activates it immediately. You can review the exact change and roll it back. Reports remain on your machine; nothing uploads automatically.

## Questions

**Will it change what’s on the SSD?** Inspection and persistent data mounts are read-only. The persistence command changes only its owned host configuration after verification.

**Does it merge my home directories?** It provides evidence and a decision matrix for bind mounts or pooling. Writable migration and pooling need a separate plan; existing files are preserved.

**Do I need npm?** No. Clone the repository and run `./bin/tool inventory` with Python. [Requirements and examples](docs/USAGE.md#requirements).

**What is verified?** In-file tests, pseudo-terminal checks, and package-install checks are documented in [Validation](docs/VALIDATION.md). Windows artifacts describe an installation; they do not prove bootability.

[Usage](docs/USAGE.md) · [Features](FEATURES.json) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

---

**[zarai-ai](https://github.com/zarai-ai)** — Building a better tomorrow, today.<br>
<sub>An ‘Anti-Intelligence’ Production · “Quantum supremacy will be OURS!”</sub><br>
<sub>EchoAI Labs · MIT licensed.</sub>
