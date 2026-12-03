# Architecture

## Implementation boundary

`src/disker.py` is the canonical implementation and contains its own tests. Launchers provide transport only. There is no daemon, remote service, background scheduler, npm dependency graph, or runtime package installation.

| Surface | Responsibility |
| --- | --- |
| `bin/tool` | POSIX launcher for the system Python |
| `src/inspect-drive.sh` | Compatibility launcher |
| `bin/disker.cjs` | npm executable: direct Python child, argument/status/signal forwarding |
| `src/disker.py` | CLI, evidence collection, persistence transactions, self-tests |
| `archive/inspect-drive.original.sh` | Preserved original, never an operational dependency |
| `docs/` and root Markdown | Operator and maintainer documentation |

```mermaid
flowchart TD
    A["Direct or npm launcher"] --> B["Python command dispatch"]
    B --> C["Inventory and preview"]
    B --> D["Read-only acquisition"]
    B --> E["Persistence transaction"]
    D --> F["Windows and file evidence"]
    F --> G["Private local reports"]
    G --> E
    E --> H["Owned fstab block and ledger"]
    D --> I["Verified cleanup"]
```

## Sections

The source's S1–S7 table is the implementation map. Keep documentation and feature metadata consistent with it.

| Section | Concern | Main evidence or output |
| --- | --- | --- |
| S1 | Runtime, configuration, process lifecycle, plain logs | Exit status, command results, stderr events |
| S2 | Device inventory, signatures, UUID and current identity | `devices.json`, `devices.txt` |
| S3 | Exclusive-use checks, read-only acquisition, resource ownership | `mount_verification.json`, `mount.log` |
| S4 | Windows paths, base-hive parsing, qualified interpretation | `windows_evidence.json` |
| S5 | Profile/content traversal and whole-file hash selection | `users_summary.json`, `top_files.csv` |
| S6 | Reports, optional health observations, measured costs | `status.json`, `summary.txt`, `metrics.json`, `health.json` |
| S7 | Plan, verify, apply, rollback, and in-file self-tests | JSON command results, `/var/lib/disker/` transaction ledger |

Inspection reports use schema version 1. A command can leave useful partial evidence while returning a nonzero exit code. Consumers must consult status and per-field outcomes rather than infer completeness from file presence.

## Persistence state

```mermaid
stateDiagram-v2
    [*] --> Prepared: Reviewed plan and current verification
    Prepared --> Applied: Mount and postconditions verified
    Prepared --> Recovered: Failure and complete recovery
    Prepared --> RecoveryRequired: Recovery cannot be completed
    Applied --> RolledBack: Reviewed rollback succeeds
    Applied --> RollbackIncomplete: Cleanup or ownership conflict
    RollbackIncomplete --> RolledBack: Reviewed recovery succeeds
```

The durable ledger records the plan, prior-file bytes/hash, transaction-written hash, owned target identity, mount identity, and transaction state. Apply refuses a conflicting `fstab` change after verification. Repeated apply is a no-op only when the existing owned configuration and current mount still satisfy the reviewed state. A recovered or rolled-back ledger is not silently reused as a new transaction.

Recovery changes only resources whose ownership is re-established. Unrelated configuration edits are preserved. Graceful signal handling covers supported signals; uncatchable termination and power failure remain distinct recovery cases.

## Process and terminal behavior

Subprocesses receive argument arrays. The npm shim starts `/usr/bin/python3 -I` directly and forwards supported signals only to its child. It never uses a shell command string or process-group kill. The Python implementation owns any further child cleanup.

Logs use newline-delimited, timestamped messages on stderr. Progress uses periodic ordinary lines; labels and filenames are escaped before appearing as terminal log text. There is no cursor-position animation, terminal reset, or instruction to kill the caller's shell.

## Verification layers

The in-file standard-library suite separates S1–S7 cases and pseudo-terminal checks. Packaging checks verify the actual npm file list, argument forwarding, exit propagation, and local-directory/archive invocation. Neither layer substitutes for disposable-image kernel integration or physical-device validation. Real hardware mounts and Docker integration were not executed in this development environment.
