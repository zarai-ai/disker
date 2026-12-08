<!-- Generated from templates/docs/EXECUTIVE_SUMMARY.md.in; edit the template or config. -->
# Volstow at a glance

**Know what’s on that drive. Keep it within reach.**

Volstow helps Linux users turn an unfamiliar drive into a clear inventory, useful saved-file evidence, and a persistent read-only mount. It runs directly from a checkout or through the short `volstow` npm command. Inspection and mount setup work without a reboot.

## Three useful outcomes

| Goal | Result |
| --- | --- |
| Identify a volume | Device size, filesystem, UUID, and current use |
| Find what is worth keeping | Profile and file totals, large-file candidates, selected full-file hashes, and Windows base-hive identity fields |
| Make it available again | An inspectable NTFS/ext4 mount plan, current-state verification, immediate apply, and scoped rollback |

Reports are local JSON, CSV, and text. They provide a concrete handoff to another person or tool without an automatic upload or external service.

## First run and upgrade

Keep the downloaded repository or package together. The old `src/inspect-drive.sh` entry point is now a compatibility launcher; the canonical implementation and self-tests are in `src/tool.py`.

```sh
./bin/tool inventory
sudo ./bin/tool inspect --target /dev/disk/by-uuid/YOUR_UUID
```

Choose the UUID from the inventory. The command prints the report directory; start with `summary.txt` and `status.json`. Use `./bin/tool self-test --json` to run the included suite. [Usage](USAGE.md) covers the optional npm command, faster scans, reports, and the complete persistence workflow.

## Terminal issue and fix

The earlier script was reported to close a terminal window. Controlled pseudo-terminal experiments reproduced shell termination when its top-level exit guard was pasted or the script was sourced; its top-level `exec` could also replace the caller’s shell. Normal child execution returned to an intact parent shell. The original GUI incident’s exact invocation was unavailable, so its specific cause remains unconfirmed. The new launchers isolate shell effects, while Python owns child cleanup, supported signals, and exit status. The original and detailed evidence remain available in [Forensics](FORENSICS.md).

## Scope and verification

This release inspects and persists read-only volumes. Writable `/home` migration and pooling remain planning aids; Windows artifacts and base-hive fields do not establish bootability. NTFS initially uses root access, while ext4 retains existing permissions.

[Validation](VALIDATION.md) records the executed tests and package checks. The versioned validation records distinguish published-release results from current candidate checks. Real hardware acquisition and cold-boot verification remain separate from these fixture and terminal tests.

## Identity and installation upgrade

The public name, command, npm package and repository links now derive from `config/brand.json`. Technical defaults are in `config/defaults.json`; existing storage records retain their schema-1 namespace. Runtime identity updates immediately, while `python3 tools/project.py sync` refreshes checked-in documentation and distribution files. CI rejects drift. `--print-launcher` locates the direct privileged launcher across npm, pnpm, Yarn and Bun layouts.
