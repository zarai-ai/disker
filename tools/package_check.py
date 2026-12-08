#!/usr/bin/env python3
"""Check an npm-family package without altering the user's package-manager setup.

Local archives exercise installation and execution, not public registry lookup.
Use --published after publication; optionally retain --archive as the reference.
All subprocesses run as the current non-root user in a disposable directory.
"""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import urlsplit


PAYLOAD = (
    "config/defaults.json",
    "config/brand.json",
    "src/tool.py",
    "bin/cli.cjs",
    "bin/tool",
)
OUTPUT_LIMIT = 65536
FILE_LIMIT = 32 * 1024 * 1024


class CheckError(Exception):
    """An observed verification failure, or an explicit unmet prerequisite."""

    def __init__(self, message, blocked=False):
        super().__init__(message)
        self.blocked = blocked


def beneath(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_reference(archive, checkout):
    wanted = ("package.json",) + PAYLOAD
    if archive:
        try:
            with tarfile.open(str(archive), "r:gz") as packed:
                members = {}
                for member in packed:
                    path = PurePosixPath(member.name)
                    if (
                        path.is_absolute()
                        or ".." in path.parts
                        or not path.parts
                        or path.parts[0] != "package"
                        or not (member.isfile() or member.isdir())
                    ):
                        raise CheckError("Archive contains an unsafe member")
                    relative = str(PurePosixPath(*path.parts[1:]))
                    if relative not in wanted:
                        continue
                    if relative in members or not member.isfile():
                        raise CheckError(
                            "Archive has a duplicate or invalid required file"
                        )
                    if member.size > FILE_LIMIT:
                        raise CheckError("Archive required file exceeds size limit")
                    handle = packed.extractfile(member)
                    if handle is None:
                        raise CheckError("Archive required file cannot be read")
                    members[relative] = handle.read(FILE_LIMIT + 1)
        except (OSError, tarfile.TarError) as error:
            raise CheckError("Cannot read package archive: " + str(error)) from error
    else:
        members = {}
        for name in wanted:
            path = checkout / name
            try:
                if path.stat().st_size > FILE_LIMIT:
                    raise CheckError("Reference file exceeds size limit: " + name)
                members[name] = path.read_bytes()
            except OSError as error:
                raise CheckError("Reference file unavailable: " + name) from error
    missing = sorted(set(wanted) - set(members))
    if missing:
        raise CheckError("Package is missing required files: " + ", ".join(missing))
    try:
        manifest = json.loads(members["package.json"])
        defaults = json.loads(members["config/defaults.json"])
        brand = json.loads(members["config/brand.json"])
    except (ValueError, UnicodeError) as error:
        raise CheckError("Reference package/configuration JSON is invalid") from error
    if not all(isinstance(value, dict) for value in (manifest, defaults, brand)):
        raise CheckError("Package and configuration JSON must contain objects")
    name = manifest.get("name", "")
    version = manifest.get("version", "")
    bins = manifest.get("bin")
    if not isinstance(name, str) or not re.fullmatch(
        r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", name
    ):
        raise CheckError("Package name is invalid")
    if not isinstance(version, str) or not re.fullmatch(
        r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", version
    ):
        raise CheckError("Package version must be an exact version")
    if not isinstance(bins, dict) or len(bins) != 1:
        raise CheckError("Package must expose exactly one named executable")
    command, entry = next(iter(bins.items()))
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", command):
        raise CheckError("Package executable name is invalid")
    if entry != "bin/cli.cjs":
        raise CheckError("Package executable must point to bin/cli.cjs")
    if defaults.get("version") != version:
        raise CheckError("Package and canonical configuration versions differ")
    hooks = {"preinstall", "install", "postinstall", "prepare"}
    scripts = manifest.get("scripts", {})
    if not isinstance(scripts, dict):
        raise CheckError("Package scripts must be an object")
    if hooks.intersection(scripts):
        raise CheckError("Package contains an installation lifecycle hook")
    if any(manifest.get(key) for key in ("dependencies", "optionalDependencies")):
        raise CheckError("Package unexpectedly contains runtime dependencies")
    distribution = defaults.get("distribution", {})
    if not isinstance(distribution, dict):
        raise CheckError("Distribution configuration must be an object")
    registry = distribution.get("npm_registry", "https://registry.npmjs.org")
    if not isinstance(registry, str):
        raise CheckError("Registry configuration must be a URL string")
    parsed = urlsplit(registry)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise CheckError("Registry must be an HTTPS URL without credentials")
    return {
        "name": name,
        "version": version,
        "command": command,
        "registry": registry,
        "manifest": manifest,
        "files": members,
    }


def isolated_environment(root, original):
    # Preserve the actual HOME, never redirect it. Explicit manager settings and
    # XDG directories isolate writes; Yarn's fixed home-rc lookup is guarded.
    keep = {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "NODE_EXTRA_CA_CERTS",
        "SYSTEMROOT",
        "VOLTA_HOME",
        "ASDF_DIR",
        "ASDF_DATA_DIR",
        "MISE_DATA_DIR",
        "MISE_CONFIG_DIR",
        "FNM_DIR",
        "NVM_DIR",
        "NVM_BIN",
        "NODENV_ROOT",
    }
    env = {key: value for key, value in original.items() if key in keep}
    env.update({"CI": "1", "NO_COLOR": "1", "TERM": "dumb"})
    for key, relative in {
        "XDG_CONFIG_HOME": "xdg/config",
        "XDG_CACHE_HOME": "xdg/cache",
        "XDG_DATA_HOME": "xdg/data",
        "XDG_STATE_HOME": "xdg/state",
        "COREPACK_HOME": "corepack",
        "TMPDIR": "tmp",
        "NPM_CONFIG_CACHE": "npm/cache",
    }.items():
        path = root / relative
        path.mkdir(parents=True, exist_ok=True)
        env[key] = str(path)
    for key, relative in {
        "NPM_CONFIG_USERCONFIG": "empty-user.npmrc",
        "NPM_CONFIG_GLOBALCONFIG": "empty-global.npmrc",
    }.items():
        path = root / relative
        path.write_text("")
        env[key] = str(path)
    env.update(
        {
            "NPM_CONFIG_IGNORE_SCRIPTS": "true",
            "NPM_CONFIG_AUDIT": "false",
            "NPM_CONFIG_FUND": "false",
            "NPM_CONFIG_UPDATE_NOTIFIER": "false",
            "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
            "COREPACK_ENABLE_PROJECT_SPEC": "0",
        }
    )
    return env


def redact(text):
    text = re.sub(r"(https?://)[^\s/@]+@", r"\1[redacted]@", text)
    text = re.sub(r"\bnpm_[A-Za-z0-9]{20,}\b", "[redacted-token]", text)
    return re.sub(
        r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)\S+",
        r"\1[redacted]",
        text,
    )


class Runner:
    def __init__(self, cwd, env, timeout, records, progress=True):
        self.cwd = cwd
        self.env = env
        self.timeout = timeout
        self.records = records
        self.progress = progress

    def run(self, label, arguments):
        if self.progress:
            print("[package-check] " + label, file=sys.stderr, flush=True)
        started = time.monotonic()
        timed_out = False
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            try:
                process = subprocess.Popen(
                    [str(arg) for arg in arguments],
                    cwd=str(self.cwd),
                    env=self.env,
                    stdin=subprocess.DEVNULL,
                    stdout=stdout,
                    stderr=stderr,
                    start_new_session=True,
                )
            except OSError as error:
                raise CheckError("Cannot start " + label + ": " + str(error)) from error
            try:
                process.wait(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                # This group belongs solely to the session created above.
                # Do not reap the leader during the grace period: retaining its
                # PID also prevents unrelated process-group ID reuse.
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, sig)
                    except ProcessLookupError:
                        pass
                    if sig == signal.SIGTERM:
                        time.sleep(0.2)
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired as error:
                    raise CheckError(
                        label + " could not be reaped after timeout"
                    ) from error
            output = []
            for handle in (stdout, stderr):
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(0)
                value = handle.read(OUTPUT_LIMIT).decode("utf-8", "replace")
                if size > OUTPUT_LIMIT:
                    value += "\n[output truncated]"
                output.append(redact(value))
        self.records.append(
            {
                "step": label,
                "exit_code": process.returncode,
                "timed_out": timed_out,
                "seconds": round(time.monotonic() - started, 3),
                "stdout": output[0],
                "stderr": output[1],
            }
        )
        if timed_out:
            raise CheckError(label + " exceeded its subprocess timeout")
        if process.returncode:
            raise CheckError(label + " failed (exit " + str(process.returncode) + ")")
        return output[0]


def inspect_install(launcher_output, reference, case_root):
    value = launcher_output.strip()
    if not value or "\n" in value or not Path(value).is_absolute():
        raise CheckError("--print-launcher did not return one absolute path")
    try:
        launcher = Path(value).resolve(strict=True)
    except OSError as error:
        raise CheckError("Installed launcher is not a physical file") from error
    if not beneath(launcher, case_root.resolve()) or launcher.parts[-2:] != (
        "bin",
        "tool",
    ):
        raise CheckError("Installed launcher escaped its isolated package location")
    package_root = launcher.parent.parent
    hashes = {}
    for name in PAYLOAD:
        try:
            path = (package_root / name).resolve(strict=True)
            if not beneath(path, package_root) or path.stat().st_size > FILE_LIMIT:
                raise CheckError(
                    "Installed required file escaped its package or is too large"
                )
            data = path.read_bytes()
        except OSError as error:
            raise CheckError("Installed required file unavailable: " + name) from error
        if data != reference["files"][name]:
            raise CheckError("Installed bytes differ from reference: " + name)
        hashes[name] = digest(data)
    try:
        metadata = (package_root / "package.json").resolve(strict=True)
        if not beneath(metadata, package_root) or metadata.stat().st_size > FILE_LIMIT:
            raise CheckError(
                "Installed package metadata escaped its package or is too large"
            )
        installed = json.loads(metadata.read_bytes())
    except (OSError, ValueError) as error:
        raise CheckError(
            "Installed package metadata is unavailable or invalid"
        ) from error
    if not isinstance(installed, dict):
        raise CheckError("Installed package metadata must contain an object")
    for key in ("name", "version", "bin"):
        if installed.get(key) != reference["manifest"].get(key):
            raise CheckError("Installed package metadata differs: " + key)
    if not os.access(str(launcher), os.X_OK):
        raise CheckError("Installed direct launcher is not executable")
    return hashes


def manager_setup(manager, executable, root, reference, source, published, env):
    command = reference["command"]
    area = root / manager
    area.mkdir(parents=True, exist_ok=True)
    env["NPM_CONFIG_REGISTRY"] = reference["registry"]
    if manager == "npm":
        prefix = area / "prefix"
        env["NPM_CONFIG_PREFIX"] = str(prefix)
        install = [
            executable,
            "install",
            "--global",
            "--prefix",
            prefix,
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            source,
        ]
        run = [prefix / "bin" / command]
        npx = shutil.which("npx")
        if not npx:
            raise CheckError("npm runner checks require npx on PATH", True)
        one_off = (
            [npx, "--yes", source]
            if published
            else [npx, "--yes", "--package=" + str(source), command]
        )
    elif manager == "pnpm":
        binary_dir = area / "bin"
        binary_dir.mkdir()
        env["PNPM_HOME"] = str(area / "home")
        env["PATH"] = str(binary_dir) + os.pathsep + env.get("PATH", "")
        env.update(
            {
                "PNPM_CONFIG_REGISTRY": reference["registry"],
                "PNPM_CONFIG_IGNORE_SCRIPTS": "true",
                "PNPM_CONFIG_UPDATE_NOTIFIER": "false",
                "PNPM_CONFIG_GLOBAL_DIR": str(area / "global"),
                "PNPM_CONFIG_GLOBAL_BIN_DIR": str(binary_dir),
                "PNPM_CONFIG_STORE_DIR": str(area / "store"),
            }
        )
        install = [
            executable,
            "add",
            "--global",
            "--ignore-scripts",
            source,
        ]
        run = [binary_dir / command]
        one_off = (
            [executable, "dlx", source]
            if published
            else [executable, "--package=" + str(source), "dlx", command]
        )
    elif manager == "yarn":
        home_rc = Path.home() / ".yarnrc.yml"
        try:
            if home_rc.exists() and home_rc.read_bytes().strip():
                raise CheckError(
                    "Yarn reads the nonempty home .yarnrc.yml; an isolated check "
                    "cannot proceed without a clean user profile",
                    blocked=True,
                )
        except OSError as error:
            raise CheckError(
                "Cannot verify Yarn home configuration isolation", True
            ) from error
        if reference["manifest"].get("preferUnplugged") is not True:
            raise CheckError(
                "Yarn requires preferUnplugged: true in the published manifest"
            )
        env.update(
            {
                "YARN_RC_FILENAME": ".package-check-" + root.name + ".yarnrc.yml",
                "YARN_IGNORE_PATH": "1",
                "YARN_ENABLE_GLOBAL_CACHE": "false",
                "YARN_GLOBAL_FOLDER": str(area / "global"),
                "YARN_CACHE_FOLDER": str(area / "cache"),
                "YARN_ENABLE_TELEMETRY": "false",
                "YARN_ENABLE_SCRIPTS": "false",
                "YARN_ENABLE_IMMUTABLE_INSTALLS": "false",
                "YARN_NODE_LINKER": "pnp",
                "YARN_NPM_REGISTRY_SERVER": reference["registry"],
            }
        )
        (root / "project" / "yarn.lock").write_text("")
        dependency = source if published else reference["name"] + "@file:" + str(source)
        install = [executable, "add", "--exact", dependency]
        run = [executable, "exec", command]
        one_off = (
            [executable, "dlx", "--quiet", source]
            if published
            else [executable, "dlx", "--quiet", "--package", dependency, command]
        )
    else:
        binary_dir = area / "bin"
        config = area / "bunfig.toml"
        config.write_text(
            "[install]\nglobalDir = "
            + json.dumps(str(area / "global"))
            + "\nglobalBinDir = "
            + json.dumps(str(binary_dir))
            + "\n[install.cache]\ndir = "
            + json.dumps(str(area / "cache"))
            + "\n"
        )
        env["BUN_INSTALL_CACHE_DIR"] = str(area / "cache")
        install = [
            executable,
            "add",
            "--global",
            "--config=" + str(config),
            "--ignore-scripts",
            source,
        ]
        run = [binary_dir / command]
        one_off = (
            [executable, "x", source]
            if published
            else [executable, "x", "--package", str(source), command]
        )
    return install, run, one_off


def check_cli_output(runner, invocation, reference, label):
    version = runner.run(label + ": version", invocation + ["--version"]).strip()
    if version != reference["command"] + " " + reference["version"]:
        raise CheckError(
            "Version output does not identify the expected CLI and release"
        )
    help_text = runner.run(label + ": help", invocation + ["--help"])
    for action in ("inspect", "plan", "verify", "apply", "rollback", "self-test"):
        if action not in help_text:
            raise CheckError("Installed help is missing " + action)
    return {
        "version_output": version,
        "help_sha256": digest(help_text.encode()),
    }


def in_file_tests(runner, invocation, section, label):
    output = runner.run(
        label + ": in-file tests " + section,
        invocation + ["self-test", "--section", section, "--json"],
    )
    try:
        summary = json.loads(output)
    except ValueError as error:
        raise CheckError("In-file tests did not return valid JSON") from error
    if (
        not isinstance(summary, dict)
        or summary.get("successful") is not True
        or not isinstance(summary.get("tests"), int)
        or summary["tests"] < 1
    ):
        raise CheckError("In-file test summary did not confirm passing tests")
    return summary


def smoke(runner, invocation, reference, root, label):
    launcher = runner.run(
        label + ": locate launcher", invocation + ["--print-launcher"]
    )
    hashes = inspect_install(launcher, reference, root)
    result = check_cli_output(runner, invocation, reference, label)
    result["files_sha256"] = hashes
    return result


def one_off_smoke(runner, invocation, reference, label):
    # dlx may remove its package tree immediately after each process exits.
    # These commands read their own configuration while that tree is available.
    result = check_cli_output(runner, invocation, reference, label)
    result["in_file_tests"] = in_file_tests(runner, invocation, "S1", label)
    result["validation"] = "CLI output and in-process configuration tests"
    return result


def check(args, report):
    if sys.platform != "linux" or not hasattr(os, "geteuid"):
        raise CheckError("Package checks require Linux", True)
    if os.geteuid() == 0:
        raise CheckError("Run package checks as a non-root user", True)
    if not args.manager or not (args.archive or args.published):
        raise CheckError("Provide --manager and either --archive or --published", True)
    executable = shutil.which(args.manager)
    if not executable:
        raise CheckError("Package manager is not on PATH: " + args.manager, True)
    archive = Path(args.archive).resolve(strict=True) if args.archive else None
    checkout = Path(__file__).resolve().parent.parent
    reference = load_reference(archive, checkout)
    source = (
        reference["name"] + "@" + reference["version"]
        if args.published
        else str(archive)
    )
    report.update(
        {
            "package": reference["name"],
            "version": reference["version"],
            "executable": reference["command"],
            "manager": args.manager,
            "source": "registry" if args.published else "local_archive",
            "reference": "archive" if archive else "checkout",
            "capabilities": {
                "repeat_install": "not_run",
                "installed_runtime": "not_run",
                "in_file_tests": "not_run",
                "one_off_runner": "not_run",
                "registry_runner": "not_tested",
            },
            "limits": (
                []
                if args.published
                else [
                    "Local archive transports do not verify public registry availability or name resolution."
                ]
            ),
        }
    )
    with tempfile.TemporaryDirectory(prefix="package-check-") as temporary:
        root = Path(temporary).resolve()
        project = root / "project"
        project.mkdir()
        (project / "package.json").write_text(json.dumps({"private": True}))
        env = isolated_environment(root, os.environ)
        install, invocation, one_off = manager_setup(
            args.manager, executable, root, reference, source, args.published, env
        )
        runner = Runner(project, env, args.timeout, report["commands"])
        report["manager_version"] = runner.run(
            "package manager version", [executable, "--version"]
        ).strip()
        if args.manager == "yarn" and not report["manager_version"].startswith("4."):
            raise CheckError(
                "This target requires Yarn 4; put its pinned distribution on PATH. "
                "The checker does not change a user's Corepack selection",
                True,
            )
        snapshots = []
        for attempt in (1, 2):
            runner.run("install " + str(attempt), install)
            if args.manager == "yarn":
                binary = runner.run(
                    "verify dependency binary " + str(attempt),
                    [executable, "bin", reference["command"]],
                ).strip()
            else:
                binary = invocation[0]
            if not Path(binary).is_file():
                raise CheckError("Installation did not create the expected executable")
            if not beneath(Path(binary).resolve(strict=True), root):
                raise CheckError(
                    "Installed executable escaped its isolated test location"
                )
            snapshots.append(
                smoke(runner, invocation, reference, root, "install " + str(attempt))
            )
        if snapshots[0] != snapshots[1]:
            raise CheckError(
                "Repeat installation changed canonical bytes, help, or version"
            )
        report["capabilities"]["repeat_install"] = "passed"
        report["capabilities"]["installed_runtime"] = "passed"
        report["installed"] = snapshots[1]
        section = "all" if args.manager == "npm" else "S1"
        report["in_file_tests"] = in_file_tests(
            runner, invocation, section, "installed package"
        )
        report["capabilities"]["in_file_tests"] = "passed"
        # Keep the runner's cache, prefix and project separate from the prior
        # global/project installation. Do not depend on its post-exit files.
        runner_root = root / "one-off-runner"
        runner_project = runner_root / "project"
        runner_project.mkdir(parents=True)
        (runner_project / "package.json").write_text(json.dumps({"private": True}))
        runner_env = isolated_environment(runner_root, os.environ)
        _, _, one_off = manager_setup(
            args.manager,
            executable,
            runner_root,
            reference,
            source,
            args.published,
            runner_env,
        )
        fresh_runner = Runner(
            runner_project, runner_env, args.timeout, report["commands"]
        )
        report["one_off_runner"] = one_off_smoke(
            fresh_runner, one_off, reference, "one-off runner"
        )
        report["capabilities"]["one_off_runner"] = "passed"
        if args.published:
            report["capabilities"]["registry_runner"] = "passed"
    report["temporary_files_removed"] = True


class HarnessTests(unittest.TestCase):
    def test_npm_setup_reuses_its_precreated_isolated_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env = isolated_environment(root, {"PATH": "/usr/bin"})
            with mock.patch.object(shutil, "which", return_value="/usr/bin/npx"):
                install, invocation, _ = manager_setup(
                    "npm",
                    "/usr/bin/npm",
                    root,
                    {
                        "command": "fixture-tool",
                        "registry": "https://registry.npmjs.org",
                    },
                    "/tmp/fixture.tgz",
                    False,
                    env,
                )
            self.assertTrue(Path(env["NPM_CONFIG_CACHE"]).is_dir())
            self.assertEqual(invocation, [root / "npm/prefix/bin/fixture-tool"])
            self.assertEqual(install[-1], "/tmp/fixture.tgz")

    def test_archive_rejects_parent_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "bad.tgz"
            with tarfile.open(str(archive), "w:gz") as packed:
                info = tarfile.TarInfo("package/../../outside")
                info.size = 1
                packed.addfile(info, io.BytesIO(b"x"))
            with self.assertRaisesRegex(CheckError, "unsafe member"):
                load_reference(archive, Path(temporary))

    def test_environment_excludes_credentials_and_keeps_home(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = isolated_environment(
                Path(temporary),
                {
                    "PATH": "/usr/bin",
                    "HOME": "/actual-home",
                    "NPM_TOKEN": "secret",
                    "npm_config_userconfig": "/private-config",
                    "NODE_OPTIONS": "--require evil",
                },
            )
            self.assertEqual(env["HOME"], "/actual-home")
            self.assertNotIn("NPM_TOKEN", env)
            self.assertNotIn("NODE_OPTIONS", env)
            self.assertEqual(Path(env["NPM_CONFIG_USERCONFIG"]).read_text(), "")

    def test_launcher_cannot_escape_isolated_installation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            isolated = root / "isolated"
            isolated.mkdir()
            foreign = root / "foreign" / "bin" / "tool"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("foreign")
            with self.assertRaisesRegex(CheckError, "escaped"):
                inspect_install(str(foreign), {}, isolated)

    def test_timeout_reports_failure_and_returns_control(self):
        with tempfile.TemporaryDirectory() as temporary:
            records = []
            runner = Runner(
                Path(temporary),
                {"PATH": os.environ.get("PATH", "")},
                0.1,
                records,
                progress=False,
            )
            with self.assertRaisesRegex(CheckError, "timeout"):
                runner.run(
                    "sleep fixture",
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                )
            self.assertTrue(records[0]["timed_out"])
            self.assertIsNotNone(records[0]["exit_code"])

    def test_installed_configuration_tampering_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package_root = root / "installed"
            files = {name: b"fixture bytes" for name in PAYLOAD}
            manifest = {
                "name": "fixture-tool",
                "version": "1.0.0",
                "bin": {"fixture-tool": "bin/cli.cjs"},
            }
            for name, data in files.items():
                path = package_root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            launcher = package_root / "bin/tool"
            launcher.chmod(0o755)
            (package_root / "package.json").write_text(json.dumps(manifest))
            reference = {"manifest": manifest, "files": files}
            inspect_install(str(launcher), reference, root)
            (package_root / "config/brand.json").write_bytes(b"altered")
            with self.assertRaisesRegex(CheckError, "bytes differ.*config/brand.json"):
                inspect_install(str(launcher), reference, root)

    def test_manager_output_redacts_credentials(self):
        text = (
            "https://user:secret@example.test npm_"
            + "x" * 30
            + " Authorization: Bearer hidden"
        )
        cleaned = redact(text)
        for secret in ("secret", "x" * 30, "hidden"):
            self.assertNotIn(secret, cleaned)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", nargs="?", choices=("check", "self-test"), default="check"
    )
    parser.add_argument("--manager", choices=("npm", "pnpm", "yarn", "bun"))
    parser.add_argument(
        "--archive", help="Local .tgz to install or use as the published reference"
    )
    parser.add_argument(
        "--published",
        action="store_true",
        help="Install the exact name@version from the configured registry",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="Per-subprocess deadline, 1–600 seconds (default: 180)",
    )
    args = parser.parse_args(argv)
    if args.command == "self-test":
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(HarnessTests)
        )
        print(
            json.dumps(
                {
                    "successful": result.wasSuccessful(),
                    "tests": result.testsRun,
                    "failures": len(result.failures),
                    "errors": len(result.errors),
                    "details": stream.getvalue(),
                },
                indent=2,
            )
        )
        return 0 if result.wasSuccessful() else 1
    report = {"schema_version": 1, "status": "failed", "commands": []}
    try:
        if not 1 <= args.timeout <= 600:
            raise CheckError("--timeout must be between 1 and 600 seconds", True)
        check(args, report)
        report["status"] = "passed"
        code = 0
    except CheckError as error:
        report["status"] = "blocked" if error.blocked else "failed"
        report["reason"] = str(error)
        code = 2 if error.blocked else 1
    except (OSError, ValueError) as error:
        report["reason"] = str(error)
        code = 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
