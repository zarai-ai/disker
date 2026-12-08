<!-- Generated from templates/docs/RELEASING.md.in; edit the template or config. -->
# Releasing Volstow

## Identity first

`config/brand.json` holds the public name. `config/defaults.json` holds the release version, runtime requirements, registry and stable storage namespace. Follow [Configuration](CONFIGURATION.md) when changing either.

Before committing to a new name, check the exact name in every supported registry, the intended GitHub repository, and existing storage products. Check PyPI as well if a Python distribution is anticipated. `python3 tools/project.py name-check` performs a live, exact npm lookup. A 404 is an observation, not a reservation or ownership claim. Do not replace an existing unrelated package.

| Interface | Name authority | Current distribution |
| --- | --- | --- |
| npm, npx, pnpm, Bun, Yarn | The configured npm registry | One shared package: `volstow` |
| uv, uvx, pipx, pip | PyPI by default | No Python package is implemented or published |
| curl | The HTTPS URL and its publisher | No curl installer is implemented |

Checking more registry names does not create more installation routes. Publish and exercise a real package before advertising a route as available. Keep normal installation commands in the README; put release-maintenance commands here.

## Prepare an exact candidate

```sh
python3 tools/project.py sync
python3 tools/project.py check
python3 tools/project.py self-test
./bin/tool self-test --json
npm pack --ignore-scripts --json
```

The archive is `volstow-1.1.0.tgz`. Test it with `python3 tools/package_check.py --manager npm --archive ./volstow-1.1.0.tgz`; repeat with `pnpm`, `yarn` and `bun` using the CI-pinned manager versions. The checks install twice in temporary directories and compare actual runtime/configuration bytes. Run the CI jobs before tagging `v1.1.0`.

## First npm publication

The first publication needs the intended maintainer's authenticated npm account and any required second factor. A GitHub login does not authenticate npm. Authenticate with `npm login`, verify the account using `npm whoami`, inspect `npm publish ./volstow-1.1.0.tgz --dry-run --ignore-scripts`, then publish the reviewed archive:

```sh
npm publish ./volstow-1.1.0.tgz --access public --ignore-scripts
python3 tools/package_check.py --manager npm --archive ./volstow-1.1.0.tgz --published
```

Run the published checks for each supported manager before marking the registry route verified. The public front door is `npm install -g volstow`; a release asset URL remains an optional manual-download route.

Record `distribution.published_release` as `volstow@1.1.0` only after that exact coordinate is verified. Sync and commit the public documentation update. A later name or version change automatically invalidates the match. This record cannot reserve, rename or publish a package. Keep the original published archive as the comparison reference after such checkout changes.

## Subsequent releases

After the package exists, configure its npm trusted publisher for the actual GitHub owner, repository and **`publish.yml`** workflow filename, with publishing permission. Dispatch **Publish npm release** for the reviewed tag. The workflow checks configuration drift and repository identity, packs the tagged source, exercises the archive, publishes through OIDC, then verifies the exact registry version.

A new npm trust configuration must complete its first successful publication within the period stated by npm. Configure it when the next release is ready. A repository rename requires reviewing the trusted publisher's repository binding.

GitHub's separate **Release archive** workflow attaches an installable tarball and SHA-256 manifest to a published GitHub release. Do not overwrite an existing published npm version or replace its release evidence. If a publication already exists, verify its registry integrity and record the result instead of forcing a second upload.

## Public assets and history

The SVGs in `assets/` are generated from identity configuration. To upload a raster social preview, export the current `assets/social.svg` with a normal SVG renderer and upload that result to repository settings. Hosted repository settings and registry records are external state; local sync does not silently edit them.

Keep the original script, forensic transcripts, and prior release checksums unchanged. Record new verification in a versioned report. Existing schema-1 mount records are deliberately independent of the public name.

Sources: [npm trusted publishers](https://docs.npmjs.com/trusted-publishers/), [npm publish](https://docs.npmjs.com/cli/v11/commands/npm-publish/), [npm package naming](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#name).
