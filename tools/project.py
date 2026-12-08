#!/usr/bin/env python3
"""Resolve identity once; keep public files, manifests and artwork in agreement."""

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"\{\{\s*([a-z_][a-z_0-9]*)(?:\|(json|xml))?\s*\}\}")
HEADER = Path("metadata.header.in")
SECTION_ONE = "# S1 | Section 1 | Runtime and lifecycle"


# S1 | Configuration and derived identity
# One product name, one consistent public face.
def engine(root):
    # A drift check must not leave interpreter cache files in the checkout.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(
        "project_engine", root / "src/tool.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def context(root):
    project = engine(root).PROJECT
    brand = project["brand"]
    maker = brand["maker"]
    theme = brand["theme"]
    sentences = project["tagline"].split(". ", 1)
    headline = (
        [sentences[0] + ".", sentences[1]]
        if len(sentences) == 2 and max(map(len, sentences)) <= 36
        else textwrap.wrap(project["tagline"], width=37)
    )
    if len(headline) > 2:
        raise ValueError("brand.tagline must fit two 37-character banner lines.")
    values = dict(project)
    values.update(
        repo_url="https://github.com/" + project["repository"],
        release_tag="v" + project["version"],
        archive_name=project["package_name"].replace("@", "").replace("/", "-")
        + "-"
        + project["version"]
        + ".tgz",
        maker_tagline=maker["tagline"],
        maker_signature=maker["signature"],
        maker_motto=maker["motto"],
        maker_credit=maker["credit"],
        publisher_upper=project["publisher"].upper(),
        tagline_first=headline[0] if headline else "",
        tagline_second=headline[1] if len(headline) == 2 else "",
        background=theme["background"],
        foreground=theme["foreground"],
        muted=theme["muted"],
        accent=theme["accent"],
        wordmark_size=str(min(108, max(20, int(1000 / len(project["command"]))))),
        registry_notice=(
            ""
            if project["registry_published"]
            else "> The registry release is being prepared. The registry commands below\n"
            "> are the intended installation interface and are not published yet.\n\n"
        ),
    )
    return values


def render(source, values):
    """Templates contain data substitutions, never executable expressions."""
    from html import escape

    def substitute(match):
        key, mode = match.groups()
        if key not in values or isinstance(values[key], (dict, list)):
            raise ValueError("Unknown or non-scalar template field: " + key)
        value = values[key]
        if mode == "json":
            return json.dumps(value, ensure_ascii=False)
        if mode == "xml":
            return escape(str(value), quote=True)
        return str(value)

    result = TOKEN.sub(substitute, source)
    if "{{" in result or "}}" in result:
        raise ValueError("Unresolved template expression")
    return result


# S2 | Static public files
# A single edit reaches every supported surface.
def expected_files(root):
    values = context(root)
    result = {}
    for template in sorted((root / "templates").rglob("*.in")):
        relative = template.relative_to(root / "templates")
        content = render(template.read_text(encoding="utf-8"), values)
        if relative == HEADER:
            target = Path("src/tool.py")
            source = (root / target).read_text(encoding="utf-8")
            if source.count(SECTION_ONE) != 1:
                raise ValueError("Canonical S1 boundary is missing or ambiguous")
            content = (
                content.rstrip()
                + "\n\n"
                + SECTION_ONE
                + source.split(SECTION_ONE, 1)[1]
            )
        else:
            target = Path(str(relative)[:-3])
            if target.suffix in (".md", ".svg"):
                note = (
                    "<!-- Generated from templates/"
                    + str(relative)
                    + "; edit the template or config. -->\n"
                )
                content = note + content
        if (
            target.is_absolute()
            or ".." in target.parts
            or target.parts[0] in ("archive", ".git", "config", "templates")
            or target in result
        ):
            raise ValueError("Invalid or duplicate generated output: " + str(target))
        if target.suffix == ".json":
            json.loads(content)
        result[target] = content.encode("utf-8")
    if Path("package.json") not in result or Path("README.md") not in result:
        raise ValueError("Package and README templates are required")
    package = json.loads(result[Path("package.json")])
    if (
        package["name"] != values["package_name"]
        or package["version"] != values["version"]
    ):
        raise ValueError("Package identity differs from resolved configuration")
    if package["bin"] != {values["command"]: "bin/cli.cjs"}:
        raise ValueError("Package must expose exactly its configured command")
    if package.get("preferUnplugged") is not True:
        raise ValueError("Yarn must unpack the Python runtime")
    return result


def changes(root, expected):
    return [
        path
        for path, data in expected.items()
        if not (root / path).is_file() or (root / path).read_bytes() != data
    ]


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    descriptor, temporary = tempfile.mkstemp(prefix=".project-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            os.fchmod(output.fileno(), mode)
            output.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def synchronize(root, check=False):
    expected = expected_files(root)
    stale = changes(root, expected)
    if not check:
        for path in stale:
            atomic_write(root / path, expected[path])
    return {
        "mode": "check" if check else "sync",
        "changed": [str(p) for p in stale],
        "current": not stale if check else True,
    }


# S3 | Continuous editing and name research
# Catch drift while working, before it reaches a release.
def inputs_snapshot(root):
    paths = list((root / "config").glob("*.json")) + list(
        (root / "templates").rglob("*.in")
    )
    return tuple(
        (str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(paths)
    )


def watch(root, interval):
    previous = None
    while True:
        try:
            current = inputs_snapshot(root)
            if current != previous:
                previous = current
                report = synchronize(root)
                print(json.dumps(report), flush=True)
        except Exception as error:
            print("project: " + str(error), file=sys.stderr, flush=True)
        time.sleep(interval)


def name_check(root):
    values = context(root)
    name = values["package_name"]
    url = values["npm_registry"].rstrip("/") + "/" + urllib.parse.quote(name, safe="@")
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            package = json.load(response)
        result = {
            "name": name,
            "status": "occupied",
            "latest": package.get("dist-tags", {}).get("latest"),
            "registry": url,
        }
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise RuntimeError(
                "Registry availability is unknown: HTTP " + str(error.code)
            )
        result = {"name": name, "status": "not_found", "registry": url}
    result["reservation"] = False
    result["scope"] = (
        "Exact npm registry lookup; does not establish product-name or trademark clearance."
    )
    return result


# S4 | In-file regression tests
# Prove the rename, including the files people actually install.
def self_test(root):
    class ProjectTests(unittest.TestCase):
        def setUp(self):
            self.temporary = tempfile.TemporaryDirectory(
                prefix="project-identity-test-"
            )
            self.addCleanup(self.temporary.cleanup)
            self.root = Path(self.temporary.name)
            for directory in ("config", "templates", "src", "bin", "archive"):
                shutil.copytree(root / directory, self.root / directory)
            synchronize(self.root)

        def rename(self, name="Identity Canary"):
            path = self.root / "config/brand.json"
            brand = json.loads(path.read_text())
            brand["name"] = name
            path.write_text(json.dumps(brand, ensure_ascii=False) + "\n")

        def test_one_edit_changes_runtime_manifest_docs_and_art(self):
            self.rename()
            # Runtime reads the name immediately, even before static synchronization.
            process = subprocess.run(
                [sys.executable, "-I", str(self.root / "src/tool.py"), "--version"],
                cwd="/",
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(
                process.stdout.strip(),
                "identity-canary " + context(self.root)["version"],
            )
            synchronize(self.root)
            package = json.loads((self.root / "package.json").read_text())
            self.assertEqual(package["name"], "identity-canary")
            self.assertEqual(package["bin"], {"identity-canary": "bin/cli.cjs"})
            self.assertIn("# Identity Canary", (self.root / "README.md").read_text())
            self.assertIn(
                "npm install -g identity-canary", (self.root / "README.md").read_text()
            )
            self.assertIn(
                "identity-canary", (self.root / "assets/hero.svg").read_text()
            )
            self.assertIn(
                "Identity Canary",
                (self.root / "src/tool.py").read_text().split(SECTION_ONE)[0],
            )

        def test_second_sync_writes_nothing(self):
            first = {
                p: (self.root / p).stat().st_mtime_ns for p in expected_files(self.root)
            }
            self.assertEqual(synchronize(self.root)["changed"], [])
            self.assertEqual(
                first, {p: (self.root / p).stat().st_mtime_ns for p in first}
            )

        def test_sync_reports_the_resulting_state(self):
            self.rename()
            result = synchronize(self.root)
            self.assertTrue(result["changed"])
            self.assertTrue(result["current"])
            self.assertTrue(synchronize(self.root, check=True)["current"])

        def test_check_reports_drift_without_writing(self):
            path = self.root / "README.md"
            changed = b"manual drift\n" + path.read_bytes()
            path.write_bytes(changed)
            self.assertIn("README.md", synchronize(self.root, check=True)["changed"])
            self.assertEqual(path.read_bytes(), changed)

        def test_rename_preserves_historical_script_and_storage_identity(self):
            original = self.root / "archive/inspect-drive.original.sh"
            before = hashlib.sha256(original.read_bytes()).hexdigest()
            old = context(self.root)
            self.rename()
            synchronize(self.root)
            new = context(self.root)
            self.assertEqual(old["state_namespace"], new["state_namespace"])
            self.assertEqual(before, hashlib.sha256(original.read_bytes()).hexdigest())

        def test_unknown_template_field_fails_before_writes(self):
            path = self.root / "templates/README.md.in"
            path.write_text(path.read_text() + "\n{{misspelled_identity}}\n")
            before = (self.root / "README.md").read_bytes()
            with self.assertRaises(ValueError):
                synchronize(self.root)
            self.assertEqual(before, (self.root / "README.md").read_bytes())

        def test_archive_cannot_be_a_generated_target(self):
            original = self.root / "archive/inspect-drive.original.sh"
            before = original.read_bytes()
            template = self.root / "templates/archive/inspect-drive.original.sh.in"
            template.parent.mkdir(parents=True)
            template.write_text("accidental replacement\n")
            with self.assertRaisesRegex(ValueError, "Invalid"):
                synchronize(self.root)
            self.assertEqual(original.read_bytes(), before)

        def test_watcher_recovers_from_an_editor_rename_race(self):
            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    mock.patch(
                        __name__ + ".inputs_snapshot",
                        side_effect=[FileNotFoundError("editor save"), ("changed",)],
                    )
                )
                sync = stack.enter_context(
                    mock.patch(
                        __name__ + ".synchronize", return_value={"current": True}
                    )
                )
                stack.enter_context(
                    mock.patch(
                        __name__ + ".time.sleep", side_effect=[None, KeyboardInterrupt]
                    )
                )
                stack.enter_context(mock.patch("builtins.print"))
                with self.assertRaises(KeyboardInterrupt):
                    watch(self.root, 0.05)
                sync.assert_called_once_with(self.root)

        def test_json_and_xml_values_escape_correctly(self):
            self.assertEqual(
                json.loads(render("{{value|json}}", {"value": 'a"b'})), 'a"b'
            )
            self.assertEqual(
                render("{{value|xml}}", {"value": "<a>&"}), "&lt;a&gt;&amp;"
            )

    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(ProjectTests)
    )
    return {
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "successful": result.wasSuccessful(),
        "test_location": "in-file",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("sync", "check", "watch", "info", "name-check", "self-test")
    )
    parser.add_argument("--interval", type=float, default=0.25)
    args = parser.parse_args(argv)
    if args.interval < 0.05:
        parser.error("--interval must be at least 0.05 seconds")
    try:
        if args.action == "watch":
            watch(ROOT, args.interval)
            return 0
        if args.action in ("sync", "check"):
            result = synchronize(ROOT, check=args.action == "check")
            status = 1 if args.action == "check" and result["changed"] else 0
        elif args.action == "self-test":
            result = self_test(ROOT)
            status = 0 if result["successful"] else 1
        elif args.action == "name-check":
            result, status = name_check(ROOT), 0
        else:
            result, status = context(ROOT), 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return status
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print("project: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
