<!-- Generated from templates/TODOs.md.in; edit the template or config. -->
# Remaining work

These are **engineering estimates**, not promises or completed validation. Ranges assume an experienced Linux/Python engineer with the needed disposable fixtures and access; external approval, account recovery, hardware delivery, and unattended soak time are excluded.

| Work | Estimate | Acceptance evidence |
| --- | --- | --- |
| Real-kernel ext4 acquisition matrix | 4–8 hours | Disposable clean/dirty images; observed loop/source flags, no-replay behavior, interruption, cleanup, and write-counter interpretation |
| NTFS acquisition matrix | 6–12 hours | Clean, dirty, hibernated, reparse/offline-placeholder fixtures; explicit refusal/skips and no driver fallback |
| Cold-boot persistence verification | 4–8 hours | Isolated VM boot with present/absent/slow target; expected optional mount, service dependency behavior, and reviewed rollback after remount |
| Kernel/VM transaction failure injection | 6–12 hours | Real-system failures at backup, replace, reload, mount, verification, and rollback beyond mocked coverage; unrelated edits preserved; durable states reproducible |
| Cross-version compatibility | 3–6 hours | Actual Python 3.8+ target versions, Node LTS lines, util-linux/systemd variants; test results and supported versions recorded |
| Windows base-hive fixture expansion | 3–6 hours | Synthetic/permitted Windows variants, dirty sequences, missing values, escaped strings, and separate-ESP interpretation |
| Filesystem traversal scale measurements | 4–8 hours | Reproducible large-directory workloads, bounded memory observations, cancellation latency, and documented measured limits |
| Independent rename/release review | 1–2 hours | One-field identity change reaches all generated surfaces; registry name checked; old plans and ledger recovery stay compatible |
| Actual registry publication | 0.5–2 hours | Verified publisher identity, final archive inventory, published version, and clean-machine command verification |
| Independent security review | 8–16 hours | Reviewed privilege/input/ownership boundaries, documented findings, fixes, and regression evidence |

## Estimated release engineering effort

These ranges describe a comparable release cycle, not hours claimed for this run.

| Phase | Estimate | Deliverable |
| --- | --- | --- |
| Triage and controlled reproduction | 2–4 hours | Preserved original, launch-path evidence, qualified causal findings |
| Implementation and documentation | 12–20 hours | Commands, launchers, package, public docs and recovery paths |
| Testing and release verification | 6–12 hours | In-file regressions, PTYs, lint, package installation and CI setup |

## Deliberately outside automatic release behavior

Writable `/home` migration, automatic source deletion, disk repair, reformatting, encryption/container activation, and writable pooling need separate requirements and evidence. They are not dormant promises to execute when inspection encounters a problem.

A future pooling design must specify metadata semantics, mount dependencies, branch placement/reserves, growing-file behavior, and recovery. One file must fit one suitable branch; there is no blanket guarantee that `ENOSPC` disappears.
