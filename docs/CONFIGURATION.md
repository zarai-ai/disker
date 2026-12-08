<!-- Generated from templates/docs/CONFIGURATION.md.in; edit the template or config. -->
# Configuration

Volstow has two configuration layers. A product rename changes one field; the resolver derives the command, package name, and repository consistently.

| File | Owns | Change when |
| --- | --- | --- |
| `config/brand.json` | Display name, publisher, tagline, maker credit, visual theme | Updating the public identity |
| `config/defaults.json` | Version, runtime requirements, storage namespace, distribution settings | Changing a technical or release contract |

## Rename once

Edit `name` in `config/brand.json`. It is the only editable source for the product name. Do not add separate command, npm-name, or repository-name settings.

The resolver accepts 2–48 ASCII letters, digits, spaces, or hyphens, beginning with a letter. It lowercases the name and collapses runs of spaces/hyphens into one hyphen for the executable and repository slug. The optional npm scope is prepended to the package name; the executable remains short.

Run maintenance commands from the **checkout root**: the directory containing `package.json`, `config/`, and `tools/`. These commands are for editing the repository; installing or using Volstow does not require a watcher. They use Python's standard library, so no `npm install` is needed first.

Inspect the resolved identity:

```sh
python3 -I tools/project.py info
```

For a one-time edit, regenerate the public files and check that they agree:

```sh
npm run brand:sync
npm run brand:check
```

For continuous editing, optionally leave the watcher running in another terminal:

```sh
npm run brand:watch
```

Press **Ctrl-C** when finished. The watcher checks configuration and template edits every 0.25 seconds, regenerates changed outputs, and reports errors without publishing anything.

To start it from any directory, including your home directory, supply the checkout's absolute path:

```sh
npm --prefix /absolute/path/to/checkout run brand:watch
```

Python alone is sufficient. From the checkout root, the equivalents are `python3 -I tools/project.py sync`, `python3 -I tools/project.py check`, and `python3 -I tools/project.py watch`. The Python watcher accepts `--interval 1` for a one-second interval. Run `python3 -I tools/project.py self-test` when changing the generator itself.

## What changes, and when

| Surface | Effect of editing the name |
| --- | --- |
| Runtime help, version, lifecycle messages, report heading | Uses the installed configuration on the next invocation |
| README, usage guides, package metadata, artwork, source metadata header | Changes after `sync`, or automatically while `watch` is running |
| Generated-file checks | `check` reports drift and exits nonzero; it does not rewrite generated outputs |
| Existing mount targets and transaction ownership | Remain stable under the technical storage namespace |
| A previously installed executable | Receives the new command name when the new package is installed |
| Hosted repository and registry release | Require separate rename/publication actions with the relevant account |

Editing a checkout does not alter another installed copy. Runtime configuration is resolved next to `src/tool.py`; working-directory files and environment variables cannot override it. Keep both configuration files with the installed package.

`sync` validates templates and generated package metadata before writing outputs. Each changed file is replaced atomically, and unchanged files retain their modification times. The whole repository is not a single atomic transaction: if regeneration is interrupted, rerun `sync` and `check`.

## Edit public files at their source

Generated Markdown identifies its source template in an opening HTML comment. Edit that file under `templates/`, then synchronize. The package manifest, source metadata header, and artwork are generated too.

The operational source stays at `src/tool.py`; the transport stays at `bin/cli.cjs`. Neither filename contains the brand. Updating the generated source header preserves the code below its S1 boundary. The original script under `archive/` remains unchanged.

## Preserve existing mounts

`storage.namespace` is currently `disker`. It identifies `/mnt/disker-LABEL` targets, `/var/lib/disker/` transaction records, and owned fstab markers. Those values belong to an existing storage protocol; they are independent of the visible product name.

Leave this namespace unchanged during a rebrand. Otherwise, previously reviewed plans and ownership markers could stop matching. A deliberate protocol change needs a migration plan, compatibility checks, and recovery evidence. `storage.report_prefix` independently names new `/tmp/drive-inspect-…` inspection directories.

The in-file rename tests verify that the visible identity changes while existing plan digests, fstab blocks, ledgers, idempotent apply, and rollback retain their meaning.

## Release and distribution settings

| Setting | Purpose |
| --- | --- |
| `version` | Shared runtime and package version |
| `runtime.python_minimum` | Python requirement; currently 3.8+ |
| `runtime.node_minimum` | Node requirement for npm-family launchers; currently 22+ |
| `distribution.npm_scope` | Optional npm namespace; null selects the unscoped name |
| `distribution.npm_registry` | Registry origin for explicit availability and publication checks |
| `distribution.published_release` | Last verified exact package coordinate, or null; the installation notice clears only when it matches the current name and version |

Check the configured exact package name before publishing:

```sh
python3 -I tools/project.py name-check
```

A registry `not_found` result is a dated observation. It does not reserve a name, establish trademark clearance, or prove that a later publication will succeed. The recorded `published_release` coordinate is release metadata, not independent registry evidence. Changing only the public name or version automatically invalidates its match; an old publication cannot silently certify a new identity.

After publishing, run the package checker in registry mode and retain its actual results:

```sh
python3 -I tools/package_check.py --manager npm --archive ./volstow-1.1.0.tgz --published
```

Use the exact archive published to the registry as the reference; later documentation or configuration edits in a checkout can differ from that immutable package. Repeat for the supported managers. See [the test guide](../tests/README.md) for archive checks, repeat-installation verification, and the distinction between local packaging and public distribution.
