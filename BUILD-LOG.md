# Build and verification log

## Scope

The original artifact was preserved before source changes. The redesign exceeded
the user's 50% executable-change threshold: the copied shell file became an
isolated compatibility shim, and its Python logic was refactored into the
canonical file with commands, persistence transactions and in-file self-tests.

## Observed sequence

1. Preserved original bytes and SHA-256; reproduced child, sourced, pasted and
   terminal-primary-process paths in disposable PTYs. Exact user incident unknown.
2. Implemented isolated launchers and capsule entry points, structured reports,
   explicit persistence review and rollback, and owned-resource cleanup.
3. Reproduced and fixed a subprocess pipe-error cleanup omission. Reproduced and
   fixed indentation in a signal-test subprocess. Added regression coverage.
4. Made first-ledger directory entries durable before fstab edits. Added source
   ambiguity, automount/symlink path and output-storage refusal cases.
5. Replaced eager per-directory queues with a streaming, depth-limited walk.
   Its negative control failed against the eager walk; the new cases passed.
6. Corrected mounted guest-root permission validation, added owned remounts,
   and aligned persistence previews with execution preflight.
7. Ran the canonical suite, source/launcher static checks and provenance checks.
   See `docs/VALIDATION.md` for counts and the canonical source digest.

## Concrete environment and publication blockers

- No local Docker engine, Python 3.8 interpreter, sacrificial storage VM or actual
  user's SSD access. CI/harness and integration acceptance work are included;
  those environments have not been represented as tested.
- GitHub repository creation was completed through the signed-in browser;
  source publication uses the authenticated GitHub connector. The earlier
  sign-in blocker is resolved.
- `npm whoami --json` returned `ENEEDAUTH`. A package archive can be installed
  and executed locally without claiming that its registry version is published.

An obsolete browser tab resolved to an unrelated local service; automatic review
blocked that observation. Opening the authorized GitHub origin directly resolved
the tab mismatch. No access-control workaround was used. No target
filesystem repair, migration, writable mount or reboot was performed.
