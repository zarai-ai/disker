#!/usr/bin/env python3
# Volstow — inspect an unfamiliar disk; keep reviewed mounts across reboots.
#
# +------------------------+------------------------------------------------+
# | Section                | Purpose                                        |
# |------------------------|------------------------------------------------|
# | S1 Runtime             | Plain logs, safe commands, resolved identity   |
# | S2 Evidence            | Inventory devices and verify their identity    |
# | S3 Read-only mount     | Acquire read-only; release owned resources     |
# | S4 Windows             | Read Windows installation/version evidence     |
# | S5 Saved content       | Find user files; hash selected whole files     |
# | S6 Reports             | Write evidence and measured results            |
# | S7 Reviewed actions    | Plan, verify, apply, rollback and self-test     |
# +------------------------+------------------------------------------------+
#
# Version: 1.1.0 | License: MIT | Author: zarai-ai contributors
# Runtime: Linux, CPython 3.8+; acquisition uses standard util-linux tools.
# Entry points: volstow; bin/tool; src/inspect-drive.sh (compatibility).
# Identity: config/brand.json supplies the name; config/defaults.json supplies
# release/runtime defaults and the stable storage namespace. Both are bundled.
# This header is generated; edit templates/metadata.header.in, then run
# python3 tools/project.py sync. The operational source below is edited directly.
# Default: inventory only. Inspection does not edit fstab or repair filesystems.
# Persistence: explicit plan -> verify -> apply; reviewed data mounts are RO.
# HOLD_MOUNT=0 releases inspection mounts; 1 retains a completed verified mount.
# DEBUG=0 keeps logs concise; 1 includes commands. TARGET, TOP_N=20 and
# HASH_COUNT=50 retain the original inspection interface. No telemetry.
# Reports: private /tmp/drive-inspect-UTC_TIMESTAMP.RANDOM directories.
# Terminal contract: plain text, no mode changes, no signals to parent shells.
# Acquisition blocks source writes through its own read-only loop; unrelated
# privileged writers and device firmware remain outside its control.
# Self-tests: volstow self-test; fixtures and PTYs, no real disk mounts.
# Provenance: archive/inspect-drive.original.sh retains the original bytes.
# Research applied: isolated shims preserve caller shells; no-replay flags and
# read-only loop acquisition protect evidence; UUID checks and mount dependencies
# guide persistence. Whole-file hashing supports content comparison. Directory
# fsync persists recovery records. Yarn unpacking gives Python a real file path.
# Research citations (primary sources; application notes in docs/RESEARCH.md):
# [R1] https://www.gnu.org/software/bash/manual/bash.html
# [R2] https://man7.org/linux/man-pages/man8/losetup.8.html
# [R3] https://docs.kernel.org/admin-guide/ext4.html
# [R4] https://github.com/tuxera/ntfs-3g/wiki/Manual
# [R5] https://libguestfs.org/hivexsh.1.html
# [R6] https://www.freedesktop.org/software/systemd/man/latest/systemd.mount.html
# [R7] https://trapexit.github.io/mergerfs/latest/config/minfreespace/
# [R8] https://docs.npmjs.com/cli/v11/configuring-npm/package-json/
# [R9] https://man7.org/linux/man-pages/man2/fsync.2.html
# [R10] https://yarnpkg.com/configuration/manifest#preferUnplugged

# S1 | Section 1 | Runtime and lifecycle
# Clear signals. Predictable exits. A shell that stays yours.
# --------------------------------------------------------------------------

import argparse
import ast
import base64
import csv
import contextlib
import fcntl
import datetime as dt
import errno
import hashlib
import heapq
import io
import json
import os
import re
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import unicodedata
from pathlib import Path

SCHEMA = 1
OUT = RAW = MNT = None
HOLD = DEBUG = False
TOP, HASHES = 20, 50
FIELDS = (
    "ProductName CurrentBuild CurrentBuildNumber CurrentVersion DisplayVersion "
    "ReleaseId EditionID InstallationType UBR BuildLabEx "
    "CurrentMajorVersionNumber CurrentMinorVersionNumber"
).split()
STANDARD = ["Downloads", "Desktop", "Documents", "Pictures", "Videos", "Music"]
state = {
    "schema_version": SCHEMA,
    "stage": "initializing",
    "exit_code": None,
    "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    "issues": [],
}
devices, windows = {}, {"status": "not_examined"}
users = {"status": "not_examined", "profiles": [], "other_data": []}
mountinfo = {"status": "not_attempted", "mountpoint": None, "retained": False}
top, selected, loop, verified, completed = [], None, None, False, False
mount_id, target_dev, target_fs = None, None, None
lookups = {}
command_metrics = []
stage_metrics = {}
last_progress = 0.0
global_heap, scan_errors = [], []
inventory = initial_mounts = inventory_raw = mounts_raw = {}
flat, candidates, target, forced_id = {}, [], "", None
csv_fields = [
    "scope",
    "path",
    "path_bytes_base64",
    "size_bytes",
    "allocated_bytes",
    "mtime_ns",
    "sha256",
    "hash_status",
    "bytes_hashed",
]


class Stop(Exception):
    """An expected refusal or partial result, with a stable process exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def load_project_config(root):
    """Resolve product identity once, separately from persistent storage identity."""

    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate configuration key: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("Non-JSON configuration value: " + value)

    def read(name):
        path = Path(root) / "config" / name
        try:
            result = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=object_pairs,
                parse_constant=invalid_constant,
            )
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError("Cannot load " + str(path) + ": " + str(exc)) from exc
        if not isinstance(result, dict):
            raise ValueError(str(path) + " must contain a JSON object.")
        return result

    defaults, brand = read("defaults.json"), read("brand.json")
    if (
        type(defaults.get("schema_version")) is not int
        or defaults["schema_version"] != 1
    ):
        raise ValueError("defaults.schema_version must be 1.")
    name = brand.get("name")
    if (
        not isinstance(name, str)
        or not 2 <= len(name) <= 48
        or re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:[ -]+[A-Za-z0-9]+)*", name) is None
    ):
        raise ValueError(
            "brand.name must be 2..48 ASCII letters, digits, spaces or hyphens; start with a letter."
        )
    command = re.sub(r"[ -]+", "-", name.lower())
    publisher = brand.get("publisher")
    account_pattern = r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?"
    if (
        not isinstance(publisher, str)
        or re.fullmatch(account_pattern, publisher) is None
    ):
        raise ValueError("brand.publisher must be a lowercase GitHub/npm account name.")
    tagline = brand.get("tagline", "")
    if not isinstance(tagline, str) or any(not c.isprintable() for c in tagline):
        raise ValueError("brand.tagline must be a single printable line.")
    version = defaults.get("version")
    prerelease_identifier = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    version_pattern = (
        r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
        + r"(?:-"
        + prerelease_identifier
        + r"(?:\."
        + prerelease_identifier
        + r")*)?"
        + r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    )
    if not isinstance(version, str) or re.fullmatch(version_pattern, version) is None:
        raise ValueError("defaults.version must be a semantic version.")
    for key in ("runtime", "storage", "distribution"):
        if not isinstance(defaults.get(key), dict):
            raise ValueError("defaults." + key + " must be a JSON object.")
    runtime, storage, distribution = (
        defaults["runtime"],
        defaults["storage"],
        defaults["distribution"],
    )
    python_minimum, node_minimum = runtime.get("python_minimum"), runtime.get(
        "node_minimum"
    )
    if (
        not isinstance(python_minimum, str)
        or re.fullmatch(r"[3-9]\.[0-9]+", python_minimum) is None
    ):
        raise ValueError("runtime.python_minimum must be a major.minor version.")
    if tuple(int(part) for part in python_minimum.split(".")) < (3, 8):
        raise ValueError("runtime.python_minimum cannot be below 3.8.")
    if (
        not isinstance(node_minimum, str)
        or re.fullmatch(r"[1-9][0-9]*", node_minimum) is None
    ):
        raise ValueError("runtime.node_minimum must be a major version.")
    namespace, report_prefix = storage.get("namespace"), storage.get("report_prefix")
    for key, value in (("namespace", namespace), ("report_prefix", report_prefix)):
        if (
            not isinstance(value, str)
            or re.fullmatch(r"[a-z][a-z0-9-]{1,47}", value) is None
        ):
            raise ValueError("storage." + key + " must be a lowercase path-safe name.")
    scope = distribution.get("npm_scope")
    if scope is not None:
        if (
            not isinstance(scope, str)
            or re.fullmatch(account_pattern, scope.lstrip("@")) is None
            or scope.startswith("@@")
        ):
            raise ValueError(
                "distribution.npm_scope must be null or a valid account scope."
            )
        scope = "@" + scope.lstrip("@")
    registry = distribution.get("npm_registry")
    if (
        not isinstance(registry, str)
        or re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?/?", registry) is None
    ):
        raise ValueError("distribution.npm_registry must be an HTTPS registry origin.")
    package_name = (scope + "/" if scope else "") + command
    published_release = distribution.get("published_release")
    if published_release is not None:
        if not isinstance(published_release, str):
            raise ValueError(
                "distribution.published_release must be null or an exact name@version coordinate."
            )
        recorded_name, separator, recorded_version = published_release.rpartition("@")
        if (
            not separator
            or len(recorded_name) > 214
            or re.fullmatch(
                r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", recorded_name
            )
            is None
            or re.fullmatch(version_pattern, recorded_version) is None
        ):
            raise ValueError(
                "distribution.published_release must be null or an exact name@version coordinate."
            )
    # Publication belongs to a recorded release, not to whichever name/version
    # the user chooses next. This comparison is local; it makes no network call.
    published = published_release == package_name + "@" + version
    # A new name changes presentation, commands and distribution. It does not
    # rename the on-disk ledger or invalidate already reviewed fstab blocks.
    return {
        "name": name,
        "display_name": name,
        "command": command,
        "publisher": publisher,
        "package_name": package_name,
        "repository": publisher + "/" + command,
        "tagline": tagline,
        "version": version,
        "schema_version": defaults["schema_version"],
        "state_namespace": namespace,
        "report_prefix": report_prefix,
        "python_minimum": python_minimum,
        "node_minimum": node_minimum,
        "npm_scope": scope,
        "npm_registry": registry.rstrip("/"),
        "published_release": published_release,
        "registry_published": published,
        "brand": brand,
        "defaults": defaults,
    }


def terminal_safe(value):
    """A disk label or filename must never become a terminal escape command."""
    return "".join(
        (
            c
            if c.isprintable() and unicodedata.category(c) != "Cf"
            else ("\\x%02x" % ord(c) if ord(c) < 256 else "\\u%04x" % ord(c))
        )
        for c in str(value)
    )


def log(event, message, level="INFO"):
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"{stamp} [{level}] {event} | {terminal_safe(message)}"
    try:
        print(line, file=sys.stderr, flush=True)
    except (BrokenPipeError, OSError):
        pass
    if OUT is not None:
        try:
            with (OUT / "run.log").open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


# Resolve beside the installed program, never from the caller's working
# directory or an environment-provided file. An incomplete package stops here.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
try:
    PROJECT = load_project_config(PROJECT_ROOT)
except ValueError as config_error:
    if __name__ != "__main__":
        raise
    log("STARTING", "tool configuration")
    log("REFUSED", str(config_error), "ERROR")
    log("ENDING", "exit=12; project configuration unavailable", "ERROR")
    raise SystemExit(12)

NAME, COMMAND, VERSION = PROJECT["name"], PROJECT["command"], PROJECT["version"]
PACKAGE_NAME = PROJECT["package_name"]
STATE_NAMESPACE, REPORT_PREFIX = PROJECT["state_namespace"], PROJECT["report_prefix"]
PYTHON_MINIMUM = tuple(int(part) for part in PROJECT["python_minimum"].split("."))


def progress(message):
    """Refresh long scans at most every five seconds; never use cursor motion."""
    global last_progress
    now = time.monotonic()
    if now - last_progress >= 5:
        log("WHAT IT'S DOING", message)
        last_progress = now


def s1_runtime(args):
    """Validate configuration before touching any device or report directory."""
    global HOLD, DEBUG, TOP, HASHES
    for key in ("HOLD_MOUNT", "DEBUG"):
        if os.environ.get(key, "0") not in ("0", "1"):
            raise Stop(13, key + " must be 0 or 1.")
    HOLD = (
        bool(getattr(args, "hold_mount", False))
        or os.environ.get("HOLD_MOUNT", "0") == "1"
    )
    DEBUG = bool(getattr(args, "verbose", False)) or os.environ.get("DEBUG", "0") == "1"
    try:
        top_count = getattr(args, "top", None)
        TOP = int(os.environ.get("TOP_N", "20") if top_count is None else top_count)
        count = getattr(args, "hash_count", None)
        HASHES = int(os.environ.get("HASH_COUNT", "50") if count is None else count)
    except ValueError:
        raise Stop(13, "TOP_N and HASH_COUNT must be integers.")
    if not 1 <= TOP <= 200 or not 0 <= HASHES <= 50:
        raise Stop(13, "TOP_N must be 1..200; HASH_COUNT must be 0..50.")
    # Children search trusted system locations, never the current directory.
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/sbin:/usr/local/bin"
    os.environ["LC_ALL"] = "C.UTF-8"
    os.umask(0o077)


def require_root():
    if os.geteuid() != 0:
        raise Stop(
            13,
            "This action needs root. Review the command, then use sudo bin/tool. Do not run sudo npx.",
        )


def interrupted(signum, frame):
    raise Stop(128 + signum, "Interrupted by signal " + str(signum))


def reap_owned_child(child):
    """Close one owned command on failure; never signal a shell or process group."""
    if child is None:
        return
    try:
        if child.poll() is None:
            try:
                child.terminate()
            except ProcessLookupError:
                pass
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                raise Stop(
                    15,
                    "An owned command did not exit after SIGKILL; kernel I/O may be stuck.",
                )
    finally:
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def run(argv, log=None, stdin=None, timeout=45):
    """Run an argument list, never a shell; reap only the child we created."""
    argv = list(map(str, argv))
    if DEBUG:
        globals()["log"]("WHAT IT'S DOING", shlex.join(argv), "DEBUG")
    began, child = time.monotonic(), None
    try:
        child = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout, stderr = child.communicate(input=stdin, timeout=timeout)
        result = {
            "argv": argv,
            "returncode": child.returncode,
            "stdout": stdout.decode("utf-8", "replace"),
            "stderr": stderr.decode("utf-8", "replace"),
        }
    except subprocess.TimeoutExpired as exc:
        reap_owned_child(child)
        result = {
            "argv": argv,
            "returncode": 124,
            "stdout": (exc.stdout or b"").decode("utf-8", "replace"),
            "stderr": "TIMEOUT\n" + (exc.stderr or b"").decode("utf-8", "replace"),
        }
    except OSError as exc:
        reap_owned_child(child)
        result = {"argv": argv, "returncode": 127, "stdout": "", "stderr": str(exc)}
    except BaseException:
        reap_owned_child(child)
        raise
    command_metrics.append(
        {
            "command": Path(argv[0]).name,
            "returncode": result["returncode"],
            "elapsed_seconds": round(time.monotonic() - began, 6),
        }
    )
    if log and OUT is not None:
        try:
            with (OUT / log).open("a", encoding="utf-8") as handle:
                handle.write(
                    "$ "
                    + shlex.join(argv)
                    + "\n"
                    + result["stdout"]
                    + result["stderr"]
                    + "\nRETURN_CODE="
                    + str(result["returncode"])
                    + "\n"
                )
        except OSError as exc:
            issue("Cannot write command log: " + str(exc), 14)
    return result


def clean(value):
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {clean(str(k)): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def save(name, value):
    pending = OUT / (name + ".tmp")
    with pending.open("w", encoding="utf-8") as f:
        json.dump(clean(value), f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")
    pending.replace(OUT / name)


def text(name, value):
    (OUT / name).write_text(clean(value), encoding="utf-8")


def issue(message, code=0):
    state["issues"].append({"code": code, "message": clean(message)})


def parsed(r, description):
    if r["returncode"]:
        raise Stop(12, description + ": " + r["stderr"].strip())
    try:
        return json.loads(r["stdout"])
    except ValueError:
        raise Stop(12, description + ": invalid JSON")


# S2 | Section 2 | Device identity
# Know the bytes before choosing the disk.
# --------------------------------------------------------------------------


def flatten(nodes):
    for node in nodes:
        yield node
        yield from flatten(node.get("children", []))


def block_id(path):
    if not str(path).startswith("/dev/"):
        return None
    try:
        s = os.stat(path)
        if stat.S_ISBLK(s.st_mode):
            return f"{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}"
    except OSError:
        pass
    return None


def unescape(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), s)


def proc_mounts(data):
    rows = []
    for line in data.splitlines():
        left, right = line.split(" - ", 1)
        a, b = left.split(), right.split()
        rows.append(
            {
                "id": a[0],
                "device_id": a[2],
                "target": unescape(a[4]),
                "vfs_options": a[5].split(","),
                "fstype": b[0],
                "source": unescape(b[1]),
                "fs_options": b[2].split(","),
            }
        )
    return rows


COLUMNS = "NAME,KNAME,PKNAME,TYPE,SIZE,RO,RM,PTTYPE,PARTTYPE,FSTYPE,LABEL,UUID,PARTUUID,MOUNTPOINT,MODEL,SERIAL,TRAN,MAJ:MIN,LOG-SEC,PHY-SEC"


def s2_inventory(requested=""):
    """Inventory first. Size only proposes a candidate; it does not prove NTFS."""
    global inventory, inventory_raw, mounts_raw, initial_mounts, flat, candidates, target, forced_id
    for name in ("lsblk", "findmnt"):
        if not shutil.which(name):
            raise Stop(12, name + " is unavailable; install dependencies explicitly.")
    inventory_raw = run(
        ["lsblk", "--all", "--bytes", "--json", "--paths", "--output", COLUMNS]
    )
    inventory = parsed(inventory_raw, "lsblk")
    mounts_raw = run(
        [
            "findmnt",
            "--json",
            "--list",
            "--output",
            "SOURCE,TARGET,FSTYPE,OPTIONS,MAJ:MIN",
        ]
    )
    initial_mounts = parsed(mounts_raw, "findmnt")
    flat = {item["maj:min"]: item for item in flatten(inventory["blockdevices"])}
    target, forced_id = requested, block_id(requested) if requested else None
    candidates = [
        n
        for n in flat.values()
        if not n.get("children")
        and n["type"] not in ("loop", "rom", "zram")
        and 2700000000000 <= int(n["size"] or 0) <= 3600000000000
    ]
    if target:
        if forced_id not in flat:
            raise Stop(10, "Requested target is not an inventoried block device.")
        if flat[forced_id] not in candidates:
            candidates.append(flat[forced_id])
    devices.update(
        schema_version=SCHEMA,
        blockdevices=inventory["blockdevices"],
        mounted_state=initial_mounts,
        selection_range_bytes=[2700000000000, 3600000000000],
        candidates=[n["name"] for n in candidates],
        probes=[],
    )
    return devices


def choose_target():
    if target:
        return flat[forced_id]
    if len(candidates) != 1:
        raise Stop(
            10,
            "No unique approximately 3 TB candidate. Use inventory, then inspect --target /dev/disk/by-uuid/UUID.",
        )
    return candidates[0]


def ensure_report_storage():
    """Do not create even a log on a filesystem backed by the target disk."""
    tmp = os.path.realpath("/tmp")
    covering = [
        m
        for m in initial_mounts["filesystems"]
        if tmp == m["target"] or tmp.startswith(m["target"].rstrip("/") + "/")
    ]
    covering.sort(key=lambda m: len(m["target"]), reverse=True)
    ts = os.stat("/tmp")
    protected = {f"{os.major(ts.st_dev)}:{os.minor(ts.st_dev)}"}
    if covering:
        source_id = block_id(covering[0]["source"].split("[", 1)[0])
        if source_id:
            protected.add(source_id)
        elif covering[0]["fstype"] not in ("tmpfs", "ramfs"):
            raise Stop(16, "Cannot verify /tmp backing storage; no reports written.")
    todo = list(protected)
    while todo:
        identity = todo.pop()
        p = Path("/sys/dev/block") / identity
        underlying = []
        if (p / "slaves").exists():
            underlying += [
                (x / "dev").read_text().strip() for x in (p / "slaves").iterdir()
            ]
        if (p / "partition").exists():
            underlying.append((p.resolve().parent / "dev").read_text().strip())
        if (p / "loop/backing_file").exists():
            backing = unescape((p / "loop/backing_file").read_text().strip())
            bs = os.stat(backing)
            number = bs.st_rdev if stat.S_ISBLK(bs.st_mode) else bs.st_dev
            underlying.append(f"{os.major(number)}:{os.minor(number)}")
        for i in underlying:
            if i not in protected:
                protected.add(i)
                todo.append(i)
    proposed = {forced_id} if target else {n["maj:min"] for n in candidates}
    if protected & proposed:
        raise Stop(
            16,
            "/tmp resides on a candidate/its backing device. No reports written. Select the verified separate target explicitly.",
        )


def probe_candidates():
    for node in candidates:
        raw = run(
            ["blkid", "-p", "-c", "/dev/null", "-o", "export", node["name"]],
            "raw/probes.log",
        )
        tags = dict(
            line.split("=", 1) for line in raw["stdout"].splitlines() if "=" in line
        )
        signature = run(["file", "-sL", "--", node["name"]], "raw/probes.log")
        uuid = tags.get("UUID")
        link = (
            Path("/dev/disk/by-uuid") / uuid
            if uuid and re.fullmatch(r"[A-Za-z0-9._:-]+", uuid)
            else None
        )
        result = {
            "device": node["name"],
            "device_id": node["maj:min"],
            "blkid_returncode": raw["returncode"],
            "tags": tags,
            "file_returncode": signature["returncode"],
            "file_description": signature["stdout"].strip(),
            "uuid_link": {
                "path": str(link) if link else None,
                "resolved": os.path.realpath(link) if link and link.exists() else None,
                "matches_device": bool(link and block_id(link) == node["maj:min"]),
            },
        }
        if shutil.which("disktype"):
            result["disktype"] = run(["disktype", node["name"]], "raw/probes.log")
        devices["probes"].append(result)
    flush()


def inventory_table():
    columns = [
        "name",
        "size",
        "type",
        "pttype",
        "fstype",
        "label",
        "uuid",
        "mountpoint",
    ]
    lines = ["DEVICE\tBYTES\tTYPE\tPTTYPE\tFSTYPE\tLABEL\tUUID\tMOUNTPOINT"]
    lines += [
        "\t".join(json.dumps(n.get(k), ensure_ascii=True) for k in columns)
        for n in flat.values()
    ]
    return "\n".join(lines) + "\n"


# S3 | Section 3 | Protected acquisition
# Look closely; leave the source untouched by this path.
# --------------------------------------------------------------------------


def assert_unused(node):
    identity = node["maj:min"]
    syspath = Path("/sys/dev/block") / identity
    related = {identity}
    resolved = syspath.resolve()
    if (resolved / "partition").exists():
        related.add((resolved.parent / "dev").read_text().strip())
    if any(list((Path("/sys/dev/block") / i / "holders").iterdir()) for i in related):
        raise Stop(
            16, "Target or whole parent disk has active device-mapper/RAID holders."
        )
    seen, conflicts, inaccessible = set(), [], []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            ns = (p / "ns/mnt").stat().st_ino
            if ns in seen:
                continue
            data = (p / "mountinfo").read_text()
            seen.add(ns)
            for row in proc_mounts(data):
                if row["device_id"] in related or block_id(row["source"]) in related:
                    conflicts.append(dict(row, namespace_inode=ns, pid=p.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            inaccessible.append(p.name)
    loops = parsed(
        run(
            ["losetup", "--list", "--json", "--output", "NAME,BACK-FILE,RO"],
            "raw/loop-before.log",
        ),
        "loop inventory",
    ).get("loopdevices", [])
    aliases = [x for x in loops if block_id(x.get("back-file", "")) in related]
    swaps = [
        unescape(x.split()[0]) for x in Path("/proc/swaps").read_text().splitlines()[1:]
    ]
    active_swap = [x for x in swaps if block_id(x) in related]
    devices["use_checks"] = {
        "visible_mount_namespaces": len(seen),
        "existing_mounts": conflicts,
        "inaccessible_pids": inaccessible,
        "loop_aliases": aliases,
        "swap": active_swap,
    }
    flush()
    if conflicts or aliases or active_swap or inaccessible:
        raise Stop(
            16,
            "Exclusive inspection unavailable: existing mount, loop, swap, or inaccessible namespace; see devices.json.",
        )


def counters(node):
    try:
        a = [
            int(x)
            for x in (Path("/sys/dev/block") / node["maj:min"] / "stat")
            .read_text()
            .split()
        ]
        return {"writes_completed": a[4], "sectors_written": a[6]}
    except (OSError, ValueError, IndexError):
        return None


def owns_loop():
    if not loop or not selected or block_id(loop) is None:
        return False
    p = Path("/sys/dev/block") / block_id(loop) / "loop/backing_file"
    try:
        return block_id(unescape(p.read_text().strip())) == selected["maj:min"]
    except OSError:
        return False


def s3_mount():
    """Mount through a new read-only loop; never toggle the source device flag."""
    global loop, verified, mount_id, target_dev, target_fs
    probe = next(x for x in devices["probes"] if x["device_id"] == selected["maj:min"])
    if probe["blkid_returncode"] != 0 or probe["file_returncode"] != 0:
        raise Stop(
            12,
            "Selected device signatures unavailable/ambiguous; inspect raw/probes.log.",
        )
    fs = probe["tags"].get("TYPE")
    target_fs = fs
    options = {
        "ntfs": "norecover,no_def_opts",
        "ext2": "",
        "ext3": "noload",
        "ext4": "noload",
        "xfs": "norecovery",
        "vfat": "",
        "exfat": "",
    }
    if fs not in options or selected.get("children") or selected["type"] == "loop":
        raise Stop(
            16,
            "Unsupported/container/multi-device target: "
            + str(fs)
            + "; inventory retained, no activation attempted.",
        )
    if fs == "ntfs" and not shutil.which("ntfs-3g"):
        raise Stop(
            12, "ntfs-3g unavailable; no driver fallback or installation attempted."
        )
    state["stage"] = "3_read_only_mount"
    assert_unused(selected)
    devices["write_counters_before"] = counters(selected)
    MNT.mkdir(mode=0o700)
    previous_mask = signal.pthread_sigmask(
        signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
    )
    try:
        r = run(
            [
                "losetup",
                "--find",
                "--show",
                "--read-only",
                "--sector-size",
                str(selected["log-sec"]),
                "--",
                selected["name"],
            ],
            "mount.log",
        )
        if re.fullmatch(r"/dev/loop[0-9]+", r["stdout"].strip()):
            loop = r["stdout"].strip()
            mountinfo.update(
                status="loop_allocated",
                loop_device=loop,
                source_device=selected["name"],
                namespace="caller",
            )
            flush()
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
    if r["returncode"]:
        raise Stop(11, "Cannot create read-only acquisition device; see mount.log.")
    if not loop:
        raise Stop(11, "No verifiable loop identity returned; see mount.log.")
    lp = Path("/sys/dev/block") / str(block_id(loop))
    if (
        not re.fullmatch(r"/dev/loop[0-9]+", loop)
        or (lp / "ro").read_text().strip() != "1"
    ):
        raise Stop(11, "Loop read-only verification failed.")
    backing = unescape((lp / "loop/backing_file").read_text().strip())
    if block_id(backing) != selected["maj:min"]:
        raise Stop(11, "Loop backing-device identity mismatch.")
    opts = "ro,nosuid,nodev,noexec" + ("," + options[fs] if options[fs] else "")
    cmd = (
        ["ntfs-3g", loop, str(MNT), "-o", opts]
        if fs == "ntfs"
        else ["mount", "-i", "-n", "-t", fs, "-o", opts, loop, str(MNT)]
    )
    r = run(cmd, "mount.log")
    if r["returncode"]:
        raise Stop(
            11,
            "Read-only mount failed; recovery/repair was not attempted. See mount.log.",
        )
    try:
        check = parsed(
            run(
                [
                    "findmnt",
                    "--json",
                    "--mountpoint",
                    MNT,
                    "--output",
                    "SOURCE,TARGET,FSTYPE,OPTIONS",
                ],
                "mount.log",
            ),
            "mount verification",
        )
    except Stop as e:
        raise Stop(11, e.message)
    records = [
        x
        for x in proc_mounts(Path("/proc/self/mountinfo").read_text())
        if x["target"] == str(MNT)
    ]
    if len(records) != 1:
        raise Stop(11, "Mountpoint identity verification failed.")
    m = records[0]
    mount_id = m["id"]
    if (
        not {"ro", "nosuid", "nodev", "noexec"} <= set(m["vfs_options"])
        or "ro" not in m["fs_options"]
        or block_id(loop) is None
        or block_id(m["source"]) != block_id(loop)
    ):
        raise Stop(11, "Required read-only/source/mount flags were not established.")
    verified = True
    target_dev = MNT.stat().st_dev
    mountinfo.update(
        status="verified",
        source_device=selected["name"],
        loop_device=loop,
        requested_options=opts,
        findmnt=check,
        kernel_mount=m,
        namespace="caller",
        loop_read_only=True,
    )
    sv = os.statvfs(MNT)
    devices["target_capacity"] = {
        "total_bytes": sv.f_blocks * sv.f_frsize,
        "available_bytes": sv.f_bavail * sv.f_frsize,
        "free_bytes": sv.f_bfree * sv.f_frsize,
    }
    flush()


def cleanup_inspection(rc):
    """Release only our exact mount ID and loop backing identity."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    held = HOLD and verified and completed
    active = [
        x
        for x in proc_mounts(Path("/proc/self/mountinfo").read_text())
        if x["target"] == str(MNT)
    ]
    owned = (
        len(active) == 1
        and owns_loop()
        and block_id(active[0]["source"]) == block_id(loop)
        and (mount_id is None or active[0]["id"] == mount_id)
    )
    if active and not owned:
        rc = 15
        issue(
            "Mount/loop ownership changed; no cleanup action taken on the replacement.",
            15,
        )
    elif active and not held:
        r = run(["umount", "--", MNT], "mount.log")
        if r["returncode"]:
            rc = 15
            issue(
                "Unmount failed or mount ownership changed; manual review required. See mount.log.",
                15,
            )
    active = [
        x
        for x in proc_mounts(Path("/proc/self/mountinfo").read_text())
        if x["target"] == str(MNT)
    ]
    if loop and not active:
        backing_path = (
            Path("/sys/dev/block") / str(block_id(loop)) / "loop/backing_file"
        )
        if backing_path.exists():
            same = (
                selected
                and block_id(unescape(backing_path.read_text().strip()))
                == selected["maj:min"]
            )
            r = (
                run(["losetup", "--detach", loop], "mount.log")
                if same
                else {"returncode": 1}
            )
            if r["returncode"]:
                rc = 15
                issue("Loop detach failed or ownership changed; see mount.log.", 15)
            else:
                for attempt in range(10):
                    if not backing_path.exists():
                        break
                    time.sleep(0.1)
                if backing_path.exists():
                    rc = 15
                    issue(
                        "Loop detach is pending (still referenced); manual review required.",
                        15,
                    )
    mountinfo["retained"] = bool(active)
    owned = (
        len(active) == 1
        and owns_loop()
        and block_id(active[0]["source"]) == block_id(loop)
        and (mount_id is None or active[0]["id"] == mount_id)
    )
    mountinfo["cleanup_commands"] = (
        [
            shlex.join(["sudo", "umount", "--", str(MNT)]),
            shlex.join(["sudo", "losetup", "--detach", loop]),
        ]
        if owned
        else []
    )
    if selected:
        after = counters(selected)
        devices["write_counters_after"] = after
        before = devices.get("write_counters_before")
        if before and after and any(after[k] != before[k] for k in before):
            if rc != 15:
                rc = 16
            issue(
                "Original-device write counters changed during acquisition; external writes or inconsistency require review.",
                16,
            )
    if rc == 0 and any(x["code"] == 14 for x in state["issues"]):
        rc = 14
    state.update(
        exit_code=rc,
        finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
        collection_completed=completed,
    )
    try:
        flush()
        text(
            "status.txt",
            "EXIT_CODE="
            + str(rc)
            + "\nSTAGE="
            + state["stage"]
            + "\n"
            + "\n".join(x["message"] for x in state["issues"])
            + "\n",
        )
    except OSError as e:
        if rc not in (15, 16):
            rc = 14
        print(
            json.dumps(
                {
                    "exit_code": rc,
                    "report_write_failed": str(e),
                    "mount_retained": bool(active),
                }
            )
        )
    return rc


# S4 | Section 4 | Windows evidence
# Turn familiar folder names into defensible evidence.
# --------------------------------------------------------------------------


def resolve_ci(parts):
    if parts in lookups:
        return lookups[parts][0]
    path = MNT
    status, detail = "present", None
    for part in parts.split("/"):
        try:
            matches = [
                x for x in path.iterdir() if x.name.casefold() == part.casefold()
            ]
            if not matches:
                status = "absent"
                break
            if len(matches) != 1:
                status = "ambiguous"
                break
            path = matches[0]
            s = path.lstat()
            if stat.S_ISLNK(s.st_mode):
                status = "skipped_link"
                break
            if s.st_dev != target_dev:
                status = "skipped_other_device"
                break
        except OSError as e:
            status, detail = "unreadable", str(e)
            break
    if status not in ("present", "absent"):
        issue("Path lookup " + status + ": " + parts, 14)
    lookups[parts] = (
        path if status == "present" else None,
        {"status": status, "error": detail},
    )
    return lookups[parts][0]


def registry_values(output):
    q = r'((?:[^"\\]|\\.)*)'
    pattern = re.compile(
        r'^"'
        + q
        + r'"=(?:"'
        + q
        + r'"|str\(\d+\):"'
        + q
        + r'"|dword:([0-9a-fA-F]+))[ \t]*$',
        re.MULTILINE,
    )
    values = dict.fromkeys(FIELDS)
    for m in pattern.finditer(output):
        key, plain, expanded, number = m.groups()
        if key in values:
            values[key] = (
                int(number, 16)
                if number is not None
                else re.sub(
                    r'\\(["\\])', r"\1", plain if plain is not None else expanded
                )
            )
    return values


def examine_windows():
    evidence = {}
    for name in [
        "Windows",
        "Windows/System32/config/SOFTWARE",
        "Windows/System32/winload.efi",
        "Windows/System32/winload.exe",
        "Boot/BCD",
        "EFI/Microsoft/Boot/BCD",
        "bootmgr",
        "hiberfil.sys",
    ]:
        p = resolve_ci(name)
        try:
            s = p.lstat() if p else None
        except OSError as e:
            s = None
            lookups[name] = (None, {"status": "unreadable", "error": str(e)})
            issue("Cannot stat Windows evidence: " + name, 14)
        valid = bool(
            s
            and (
                stat.S_ISDIR(s.st_mode)
                if name == "Windows"
                else stat.S_ISREG(s.st_mode)
            )
        )
        lookup = lookups[name][1]
        evidence[name] = {
            "present": valid if lookup["status"] in ("present", "absent") else None,
            **lookup,
            "path": str(p.relative_to(MNT)) if valid else None,
            "size_bytes": s.st_size if valid and stat.S_ISREG(s.st_mode) else None,
        }
    windows.update(
        status="examined",
        paths=evidence,
        registry_values=dict.fromkeys(FIELDS),
        version_verified=False,
        bootability="not_tested",
        method="none",
        note="BCD may be on a separate EFI/system partition; absence here is not absence of Windows. A hiberfil.sys file alone does not prove active hibernation.",
    )
    hive = resolve_ci("Windows/System32/config/SOFTWARE")
    header_ok = False
    if hive and evidence["Windows/System32/config/SOFTWARE"]["present"]:
        header = b""
        try:
            fd = os.open(hive, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                header = os.read(fd, 32)
            finally:
                os.close(fd)
        except OSError as e:
            windows["hive_read_error"] = str(e)
            issue("SOFTWARE hive header could not be read: " + str(e), 14)
        header_ok = len(header) == 32 and header[:4] == b"regf"
        windows["hive_header_valid"] = header_ok
        if header_ok:
            seq1, seq2 = struct.unpack_from("<II", header, 4)
            windows["hive_sequences"] = {
                "primary": seq1,
                "secondary": seq2,
                "dirty_or_incomplete": seq1 != seq2,
            }
        if header_ok and shutil.which("hivexsh"):
            r = run(
                ["hivexsh", hive],
                stdin=b"cd \\Microsoft\\Windows NT\\CurrentVersion\nlsval\nquit\n",
            )
            text(
                "raw/registry-parser.log",
                "hivexsh read-only; returncode="
                + str(r["returncode"])
                + "\n"
                + r["stderr"],
            )
            if r["returncode"] == 0:
                windows["registry_values"] = registry_values(r["stdout"])
                v = windows["registry_values"]
                windows["version_verified"] = bool(
                    v["ProductName"]
                    and (v["CurrentBuild"] or v["CurrentBuildNumber"])
                    and v["CurrentVersion"]
                )
                windows["method"] = "hivexsh_read_only"
                windows["version_identity"] = {
                    "reported_product_name": v["ProductName"],
                    "build": v["CurrentBuildNumber"] or v["CurrentBuild"],
                    "revision": v["UBR"],
                    "display_version": v["DisplayVersion"],
                    "installation_type": v["InstallationType"],
                    "marketing_name_inferred": False,
                }
        if not windows["version_verified"]:
            issue(
                "Windows hive present, but authoritative registry fields unavailable; strings are heuristic only.",
                12,
            )
            available = (
                bool(shutil.which("strings")) and "hive_read_error" not in windows
            )
            windows["fallback"] = {
                "method": "strings_utf16le" if available else "unavailable",
                "confidence": "heuristic_unattributed",
                "matches": [],
            }
            if available:
                with (RAW / "strings-errors.log").open("wb") as err:
                    p = subprocess.Popen(
                        ["strings", "-a", "-e", "l", "-t", "x", str(hive)],
                        stdout=subprocess.PIPE,
                        stderr=err,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )
                    try:
                        for line in p.stdout:
                            if (
                                re.search(
                                    r"\bWindows (?:11|10|8|7|Vista|XP|Server|2000)\b",
                                    line,
                                )
                                and len(windows["fallback"]["matches"]) < 100
                            ):
                                windows["fallback"]["matches"].append(
                                    line.strip()[:512]
                                )
                        windows["fallback"]["returncode"] = p.wait()
                    finally:
                        p.stdout.close()
                        if p.poll() is None:
                            p.kill()
                            p.wait()
    bv = [evidence[x]["present"] for x in ["Boot/BCD", "EFI/Microsoft/Boot/BCD"]]
    bcd = True if any(bv) else None if None in bv else False
    boots = (
        any(
            evidence[x]["present"]
            for x in [
                "bootmgr",
                "Windows/System32/winload.efi",
                "Windows/System32/winload.exe",
            ]
        )
        or bcd
    )
    artifacts = evidence["Windows"]["present"] and header_ok
    windows["presence_assessment"] = (
        "windows_directory_hive_and_boot_artifacts_present"
        if artifacts and boots
        else (
            "windows_directory_and_hive_present_boot_unverified"
            if artifacts
            else "installation_not_established_from_target"
        )
    )
    windows["bcd_on_target"] = bcd
    if "hive_read_error" in windows or any(
        v["present"] is None for v in evidence.values()
    ):
        windows["presence_assessment"] += "_incomplete_inspection"
    windows["version_interpretation"] = (
        "ProductName alone can mislabel Windows 11; use build, edition and InstallationType. No boot test or registry-log replay was performed."
    )


def s4_windows():
    examine_windows()
    flush()
    return windows


# S5 | Section 5 | Saved-content inventory
# Find the files that matter, with hashes you can reuse.
# --------------------------------------------------------------------------


def push(heap, row, n):
    item = (row["size_bytes"], row["path"], row)
    if len(heap) < n:
        heapq.heappush(heap, item)
    elif item[:2] > heap[0][:2]:
        heapq.heapreplace(heap, item)


def scan(root, scope, profile=True, content=True):
    result = {
        "scope": scope,
        "files": 0,
        "logical_bytes": 0,
        "allocated_path_bytes": 0,
        "folders": {},
        "skipped_symlinks": 0,
        "skipped_special": 0,
        "errors": 0,
        "traversal_depth_limit": 128,
        "skipped_depth_limit": 0,
    }
    heap = []

    def visit(path, depth, parent_fd=None):
        try:
            progress(
                "Scanning saved content: " + scope + "; files=" + str(result["files"])
            )
            s = (
                path.lstat()
                if parent_fd is None
                else os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
            )
            if stat.S_ISLNK(s.st_mode):
                result["skipped_symlinks"] += 1
                return
            if s.st_dev != target_dev:
                result["skipped_special"] += 1
                return
            if stat.S_ISDIR(s.st_mode):
                if profile and path != root and path.parent == root:
                    result["folders"].setdefault(
                        path.name,
                        {
                            "files": 0,
                            "logical_bytes": 0,
                            "allocated_path_bytes": 0,
                            "category": (
                                "application_state"
                                if path.name.casefold() in ("appdata", ".cache")
                                else "user_content_candidate"
                            ),
                        },
                    )
                if depth >= result["traversal_depth_limit"]:
                    result["skipped_depth_limit"] += 1
                    raise OSError(
                        errno.ELOOP, "Directory traversal depth limit 128 reached"
                    )
                fd = None
                previous_mask = signal.pthread_sigmask(
                    signal.SIG_BLOCK,
                    {signal.SIGINT, signal.SIGTERM, signal.SIGHUP},
                )
                try:
                    try:
                        fd = os.open(
                            path if parent_fd is None else path.name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                            dir_fd=parent_fd,
                        )
                    finally:
                        signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
                    opened = os.fstat(fd)
                    if (opened.st_dev, opened.st_ino) != (s.st_dev, s.st_ino):
                        raise OSError(
                            errno.ESTALE,
                            "Directory identity changed before enumeration",
                        )
                    with os.scandir(fd) as it:
                        for entry in it:
                            visit(path / entry.name, depth + 1, fd)
                finally:
                    if fd is not None:
                        os.close(fd)
                return
            if not stat.S_ISREG(s.st_mode):
                result["skipped_special"] += 1
                return
            rel = path.relative_to(root) if path != root else Path(path.name)
            folder = rel.parts[0] if len(rel.parts) > 1 else "."
            app = profile and (
                folder.casefold() in ("appdata", ".cache")
                or rel.name.casefold().startswith("ntuser.")
                or rel.name.casefold() == "desktop.ini"
            )
            group = result["folders"].setdefault(
                folder,
                {
                    "files": 0,
                    "logical_bytes": 0,
                    "allocated_path_bytes": 0,
                    "category": (
                        "application_state" if app else "user_content_candidate"
                    ),
                },
            )
            if group["category"] != (
                "application_state" if app else "user_content_candidate"
            ):
                group["category"] = "mixed"
            for summary in (result, group):
                summary["files"] += 1
                summary["logical_bytes"] += s.st_size
                summary["allocated_path_bytes"] += s.st_blocks * 512
            rpath = "/" + str(path.relative_to(MNT))
            row = {
                "scope": scope,
                "path": rpath,
                "path_bytes_base64": base64.b64encode(os.fsencode(rpath)).decode(),
                "size_bytes": s.st_size,
                "allocated_bytes": s.st_blocks * 512,
                "mtime_ns": s.st_mtime_ns,
                "_identity": (
                    s.st_dev,
                    s.st_ino,
                    s.st_size,
                    s.st_mtime_ns,
                    s.st_ctime_ns,
                ),
                "sha256": None,
                "hash_status": "not_selected",
                "bytes_hashed": 0,
            }
            if not app and content:
                push(heap, row, TOP)
                push(global_heap, row, max(50, TOP))
        except OSError as e:
            result["errors"] += 1
            if len(scan_errors) < 100:
                scan_errors.append(
                    {"path": str(path.relative_to(MNT)), "error": str(e)}
                )

    visit(root, 0)
    result["largest_files"] = [x[2].copy() for x in sorted(heap, reverse=True)]
    if profile:
        result["standard_folders"] = {
            n: next(
                (
                    v
                    for k, v in result["folders"].items()
                    if k.casefold() == n.casefold()
                ),
                None,
            )
            for n in STANDARD
        }
    return result


def inventory_users():
    users.update(
        status="examined",
        scope="All regular files in Users, Windows.old/Users and home profiles, plus non-OS root entries; no symlink/junction traversal.",
        classification="Location-based candidates, not proof of authorship. AppData/.cache/profile hives are summarized but not hashed.",
        limitations=[
            "Cloud-only data, alternate data streams and symlink/junction targets are not inventoried.",
            "Allocated totals count paths and can double-count hardlinks/reflinks; they are not physical usage.",
        ],
        profiles=[],
        other_data=[],
        excluded_root_entries=[],
        skipped_entries=[],
    )
    for tree in ["Users", "Windows.old/Users", "home"]:
        base = resolve_ci(tree)
        if base and base.is_dir():
            for p in sorted(base.iterdir()):
                if p.is_symlink():
                    users["skipped_entries"].append(
                        {"path": tree + "/" + p.name, "reason": "symlink"}
                    )
                elif p.is_dir():
                    template = tree != "home" and p.name.casefold() in (
                        "default",
                        "default user",
                    )
                    result = scan(p, tree + "/" + p.name, content=not template)
                    result["profile_kind"] = (
                        "template" if template else "user_or_shared"
                    )
                    users["profiles"].append(result)
                elif p.is_file() and p.name.casefold() != "desktop.ini":
                    users["other_data"].append(
                        scan(p, "other:/" + tree + "/" + p.name, False)
                    )
    excluded = {
        x.casefold()
        for x in [
            "Users",
            "home",
            "Windows",
            "Windows.old",
            "Program Files",
            "Program Files (x86)",
            "ProgramData",
            "System Volume Information",
            "$Recycle.Bin",
            "Recovery",
            "PerfLogs",
            "Config.Msi",
            "Documents and Settings",
            "Boot",
            "EFI",
            "MSOCache",
            "pagefile.sys",
            "swapfile.sys",
            "hiberfil.sys",
            "bootmgr",
            "BOOTNXT",
            "ntldr",
            "ntdetect.com",
            "boot.ini",
            "bin",
            "sbin",
            "lib",
            "lib32",
            "lib64",
            "usr",
            "etc",
            "var",
            "proc",
            "sys",
            "dev",
            "run",
            "tmp",
            "lost+found",
            "snap",
        ]
    }
    for p in sorted(MNT.iterdir()):
        if p.name.casefold() in excluded or p.name.startswith("$"):
            users["excluded_root_entries"].append(p.name)
        elif p.is_symlink():
            users["skipped_entries"].append({"path": p.name, "reason": "symlink"})
        else:
            users["other_data"].append(scan(p, "other:/" + p.name, False))
    users["tree_lookups"] = {
        k: v[1]
        for k, v in lookups.items()
        if k in ("Users", "Windows.old/Users", "home")
    }
    users["scan_errors"] = scan_errors
    if any(x["errors"] for x in users["profiles"] + users["other_data"]):
        issue("Some user files could not be inventoried; see users_summary.json.", 14)


def hash_files():
    cache = {}
    for row in top[:HASHES]:
        path = MNT / os.fsdecode(base64.b64decode(row["path_bytes_base64"])).lstrip("/")
        fd = None
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            before = os.fstat(fd)
            key = (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            )
            if not stat.S_ISREG(before.st_mode) or before.st_dev != target_dev:
                raise OSError("Unexpected file type/device")
            if key != tuple(row["_identity"]):
                raise OSError("File identity/metadata changed since inventory")
            if target_fs == "ntfs":
                try:
                    flags = struct.unpack(
                        "=I", os.getxattr(fd, "system.ntfs_attrib")[:4]
                    )[0]
                    if flags & (0x400 | 0x1000 | 0x40000 | 0x400000):
                        row["hash_status"] = "skipped_ntfs_reparse_or_offline"
                        continue
                except (OSError, struct.error) as e:
                    row["hash_status"] = "ntfs_attributes_unavailable: " + str(e)
                    issue(
                        "Cannot verify NTFS local-data attributes: " + row["path"], 14
                    )
                    continue
            if key in cache:
                row.update(
                    sha256=cache[key], hash_status="verified_hardlink_same_inode"
                )
                continue
            h = hashlib.sha256()
            while True:
                progress(
                    "Hashing whole file: "
                    + row["path"]
                    + "; bytes="
                    + str(row["bytes_hashed"])
                )
                data = os.read(fd, 4 * 1024 * 1024)
                if not data:
                    break
                h.update(data)
                row["bytes_hashed"] += len(data)
            after = os.fstat(fd)
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ) or row["bytes_hashed"] != before.st_size:
                raise OSError("File changed or incomplete read")
            row.update(sha256=h.hexdigest(), hash_status="verified_full_file")
            cache[key] = row["sha256"]
        except OSError as e:
            row["hash_status"] = "read_failed: " + str(e)
            issue("Hash unavailable for " + row["path"] + ": " + str(e), 14)
        finally:
            if fd is not None:
                os.close(fd)


def s5_content():
    global top
    began = time.monotonic()
    inventory_users()
    top = [row[2] for row in sorted(global_heap, reverse=True)]
    stage_metrics["scan_seconds"] = round(time.monotonic() - began, 6)
    flush()
    log(
        "JUST DID",
        "Saved-content inventory collected; OS files are excluded from the hash sample.",
    )
    log(
        "ABOUT TO DO",
        "Hash up to "
        + str(HASHES)
        + " largest eligible whole files; use --hash-count 0 to skip.",
    )
    began = time.monotonic()
    hash_files()
    stage_metrics["hash_seconds"] = round(time.monotonic() - began, 6)
    hashed = {row["path"]: row for row in top}
    for group in users["profiles"] + users["other_data"]:
        for row in group["largest_files"]:
            if row["path"] in hashed:
                row.update(
                    {
                        key: hashed[row["path"]][key]
                        for key in ("sha256", "hash_status", "bytes_hashed")
                    }
                )
    flush()
    return users


# S6 | Section 6 | Reports and measured results
# Useful evidence, ready for the next decision.
# --------------------------------------------------------------------------


def flush():
    if OUT is None:
        return
    for name, data in [
        ("devices.json", devices),
        ("windows_evidence.json", windows),
        ("users_summary.json", users),
        ("mount_verification.json", mountinfo),
        ("status.json", state),
    ]:
        save(name, data)
    with (OUT / "top_files.csv.tmp").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=csv_fields, extrasaction="ignore")
        w.writeheader()
        for row in top:
            w.writerow(clean(row))
    (OUT / "top_files.csv.tmp").replace(OUT / "top_files.csv")


DECISION_MATRIX = json.loads(
    r"""{"requires_secondary_review":true,"strategies":[
{"strategy":"bind_mounts","pros":"Preserves chosen /home paths with low complexity.","cons":"One backing filesystem per directory; no automatic capacity spillover.","checks":["Confirmed UUIDs and mount dependencies","Destination data verified","Ownership, ACLs, xattrs and available space"]},
{"strategy":"per_user_bind_plus_rsync_policy","pros":"Preserves paths; controlled migration with verified copies.","cons":"Copy/move policy needs explicit approval and scheduling; no transparent spillover.","checks":["Quiesced writers","Metadata-compatible destinations","Checksum and workload verification before any source removal"]},
{"strategy":"mergerfs_pooled_mount","pros":"One namespace over existing directories; creation policy can distribute new files.","cons":"No file splitting or automatic rebalancing; one file must fit one branch; cannot guarantee no ENOSPC.","checks":["POSIX home semantics; NTFS is not a default home branch","Branch mounts required before pool/consumers","Duplicate paths and UIDs/ACLs/xattrs","Creation policy, free-space reserve, large downloads and failures","Staged pool separate from /home"]}
]}"""
)


REPORT_README = (
    NAME
    + """ inspection report

Start with status.json and mount_verification.json. Exit 0 means collection
completed within the documented scope, not that the disk is healthy.
Inspect does not repair, reformat, migrate, reboot, or change persistence.
Read-only acquisition protects this access path; it does not control firmware
or unrelated privileged writers.

After reviewing their private content, send these exact files:
devices.json
windows_evidence.json
users_summary.json
top_files.csv
mount.log

Also include status.json, mount_verification.json, summary.txt and health.json.
Attach the files together, or paste contents under those exact filenames.
Use a text editor for raw logs; filenames and raw command output are untrusted.
No report is sent automatically. Do not publish private reports in GitHub issues.

Windows values come from the base SOFTWARE hive without transaction-log replay.
Boot files may be elsewhere. No boot test occurred. Hashes cover whole selected
files; absent or skipped hashes remain explicit.

Default cleanup releases the acquisition mount and loop. HOLD_MOUNT=1 or
--hold-mount retains only a completed verified read-only mount. For release,
review the owned cleanup commands in mount_verification.json.

Exit codes: 0 complete; 10 no unique target; 11 mount verification failed;
12 parser/tool unavailable; 13 invocation/privilege; 14 partial reads;
15 cleanup/recovery needed; 16 unsafe/in-use/source write counters changed;
129 hangup; 130 interrupt; 143 termination. Partial reports remain useful.

After expert review, plan -> verify -> apply enables read-only persistence.
Keep plan.json, verification.json and transaction-result.json outside this
acquired report. See docs/USAGE.md. No writable home migration is automated.
"""
)


def initialize_reports():
    global OUT, RAW, MNT
    OUT = Path(
        tempfile.mkdtemp(
            prefix=REPORT_PREFIX
            + "-"
            + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
            + ".",
            dir="/tmp",
        )
    )
    RAW, MNT = OUT / "raw", OUT / "target"
    RAW.mkdir()
    mountinfo["mountpoint"] = str(MNT)
    text("raw/inventory.log", inventory_raw["stdout"] + inventory_raw["stderr"])
    text("raw/mounts-before.log", mounts_raw["stdout"] + mounts_raw["stderr"])
    text("devices.txt", inventory_table())
    text("README.txt", REPORT_README)
    text("mount.log", "")
    save("decision_matrix.json", DECISION_MATRIX)
    flush()
    print("REPORT_DIR=" + str(OUT), flush=True)


def s6_reports():
    """Add health observations and measured acquisition cost, not a health guarantee."""
    health = {
        "smartctl_available": bool(shutil.which("smartctl")),
        "devices": [],
        "scope": "Read-only SMART queries only; no self-test/surface scan.",
    }
    parents, todo = set(), [selected["maj:min"]]
    while todo:
        identity = todo.pop()
        if identity in parents:
            continue
        parents.add(identity)
        n = flat.get(identity, {})
        pk = n.get("pkname")
        if pk and block_id(pk):
            todo.append(block_id(pk))
        sy = Path("/sys/dev/block") / identity / "slaves"
        if sy.exists():
            todo.extend((p / "dev").read_text().strip() for p in sy.iterdir())
    if health["smartctl_available"]:
        for identity in sorted(parents):
            n = flat.get(identity, {})
            if n.get("type") != "disk":
                continue
            r = run(
                ["smartctl", "-a", "-j", "-n", "standby,0", n["name"]], "raw/health.log"
            )
            try:
                payload = json.loads(r["stdout"])
            except ValueError:
                payload = {"error": r["stderr"], "status": "unavailable"}
            health["devices"].append(
                {
                    "device": n["name"],
                    "returncode_bitmask": r["returncode"],
                    "result": payload,
                }
            )
    save("health.json", health)
    names = [Path(flat[x]["name"]).name for x in parents if x in flat] + [
        Path(loop).name
    ]
    r = run(["dmesg", "--color=never"])
    messages = [
        s
        for s in r["stdout"].splitlines()
        if any(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", s) for n in names)
    ]
    text(
        "kernel_messages.txt",
        "\n".join(messages[-200:]) + ("\n" + r["stderr"] if r["returncode"] else "\n"),
    )
    lines = ["SCOPE\tFILES\tLOGICAL_BYTES\tALLOCATED_PATH_BYTES"]
    lines += [
        "\t".join(
            map(
                str,
                [
                    json.dumps(x["scope"], ensure_ascii=True),
                    x["files"],
                    x["logical_bytes"],
                    x["allocated_path_bytes"],
                ],
            )
        )
        for x in users["profiles"] + users["other_data"]
    ]
    text(
        "summary.txt",
        "\n".join(lines)
        + "\nWINDOWS_ASSESSMENT="
        + windows["presence_assessment"]
        + "\n",
    )

    groups = users["profiles"] + users["other_data"]
    hashed_bytes = sum(row["bytes_hashed"] for row in top)
    metrics = dict(
        stage_metrics,
        commands=command_metrics,
        inventoried_files=sum(group["files"] for group in groups),
        inventoried_logical_bytes=sum(group["logical_bytes"] for group in groups),
        bytes_hashed=hashed_bytes,
        full_hashes=sum(bool(row["sha256"]) for row in top),
        hash_mib_per_second=round(
            hashed_bytes
            / 1048576
            / max(stage_metrics.get("hash_seconds", 0), 0.000001),
            3,
        ),
        note="Measured workload only; cached reads affect throughput. This is not a disk benchmark or full-surface check.",
    )
    save("metrics.json", metrics)
    return metrics


def inspect(args):
    global selected, completed
    state["stage"] = "S2_inventory"
    s2_inventory(args.target)
    if args.dry_run:
        node = choose_target()
        print(
            json.dumps(
                clean(
                    {
                        "dry_run": True,
                        "candidate": node,
                        "would_probe": ["blkid", "file", "disktype_if_available"],
                        "would_mount": "new read-only loop with explicit no-recovery filesystem flags",
                        "persistent_changes": False,
                        "reports_created": False,
                    }
                ),
                indent=2,
            )
        )
        return 0
    require_root()
    missing = [
        name
        for name in ("blkid", "file", "losetup", "mount", "umount")
        if not shutil.which(name)
    ]
    if missing:
        raise Stop(12, "Missing tools: " + ", ".join(missing))
    ensure_report_storage()
    initialize_reports()
    rc = 0
    try:
        log("WHAT IT'S DOING", "Confirm filesystem signatures and UUID mappings.")
        probe_candidates()
        selected = choose_target()
        devices["selected_target"] = selected["name"]
        log(
            "JUST DID",
            "Selected " + selected["name"] + " from authoritative byte-size inventory.",
        )
        state["stage"] = "S3_read_only_mount"
        log(
            "ABOUT TO DO",
            "Establish a verified read-only acquisition mount; no repair or reboot.",
        )
        s3_mount()
        log(
            "JUST DID",
            "Kernel read-only flags, source identity and acquisition loop verified.",
        )
        state["stage"] = "S4_windows_evidence"
        log(
            "WHAT IT'S DOING",
            "Check Windows installation artifacts and read the SOFTWARE hive.",
        )
        s4_windows()
        state["stage"] = "S5_saved_content"
        log("WHAT IT'S DOING", "Inventory user profiles and non-OS root content.")
        s5_content()
        state["stage"] = "S6_reports"
        s6_reports()
        completed = True
        codes = [entry["code"] for entry in state["issues"]]
        rc = 14 if 14 in codes else 12 if 12 in codes else 0
    except Stop as exc:
        rc = exc.code
        issue(exc.message, rc)
        log("REFUSED" if rc not in (130, 143) else "INTERRUPTED", exc.message, "ERROR")
    except Exception as exc:
        rc = 14
        issue(type(exc).__name__ + ": " + str(exc), rc)
        log("ERROR", str(exc), "ERROR")
        if DEBUG:
            traceback.print_exc()
    finally:
        log("ABOUT TO DO", "Release owned inspection resources and finalize status.")
        try:
            rc = cleanup_inspection(rc)
        except Exception as exc:
            rc = 15
            log(
                "CLEANUP REQUIRED",
                "Cleanup could not be verified: "
                + str(exc)
                + "; report directory="
                + str(OUT),
                "ERROR",
            )
    return rc


# S7 | Section 7 | Reviewed persistence and self-test
# Keep the mount. Keep control. Prove the guardrails.
# --------------------------------------------------------------------------

# Persistence functions and self-tests are defined here; importing the file
# only defines functions. CLI dispatch is the sole operational entry point.

PERSIST_FSTAB = Path("/etc/fstab")
# This namespace is a storage protocol, not the product's current display name.
# Keep it stable so existing plans, ledgers and fstab ownership survive a rename.
PERSIST_ROOT = Path("/var/lib") / STATE_NAMESPACE
PERSIST_MOUNT_ROOT = Path("/mnt")
PERSIST_FILES = ("devices.json", "mount_verification.json", "status.json")
PERSIST_OPTIONS = {
    "ext4": "ro,nosuid,nodev,noexec,noload,nofail",
    "ntfs": "ro,nosuid,nodev,noexec,norecover,no_def_opts,nofail",
}


def _p_hash(data):
    return hashlib.sha256(data).hexdigest()


def _p_digest(value):
    return _p_hash(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode()
    )


def _p_path_guard(path):
    """Reject automount paths and links before a lookup could trigger them."""
    absolute = Path(os.path.abspath(path))
    automounts = [
        row["target"]
        for row in proc_mounts(Path("/proc/self/mountinfo").read_text())
        if row["fstype"] == "autofs"
    ]
    for part in reversed([absolute] + list(absolute.parents)):
        if any(
            str(part) == mount or str(part).startswith(mount.rstrip("/") + "/")
            for mount in automounts
        ):
            raise Stop(17, "Automount path refused before lookup: " + str(part))
        try:
            metadata = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(metadata.st_mode):
            raise Stop(17, "Symlink path refused: " + str(part))
    return absolute


def _p_read(path):
    path = _p_path_guard(path)
    if path.absolute() != path.resolve():
        raise Stop(17, "Symlink path refused: " + str(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_size > 32 * 1024 * 1024:
            raise Stop(17, "Expected bounded regular file: " + str(path))
        with os.fdopen(os.dup(fd), "rb") as f:
            return f.read(), s
    finally:
        os.close(fd)


def _p_evidence(report_dir):
    root = _p_path_guard(report_dir)
    if root != root.resolve() or not root.is_dir():
        raise Stop(17, "Report directory must not traverse symlinks.")
    blobs = {n: _p_read(root / n)[0] for n in PERSIST_FILES}
    evidence = {n: json.loads(b) for n, b in blobs.items()}
    devices, mount, status = (evidence[n] for n in PERSIST_FILES)
    if not status.get("collection_completed") or status.get("exit_code") not in (
        0,
        12,
        14,
    ):
        raise Stop(17, "Inspection did not complete sufficiently for a mount plan.")
    if mount.get("status") != "verified" or not mount.get("loop_read_only"):
        raise Stop(17, "A verified read-only inspection is required.")
    name = devices.get("selected_target")
    nodes = [n for n in flatten(devices["blockdevices"]) if n["name"] == name]
    if len({n["maj:min"] for n in nodes}) != 1 or not nodes:
        raise Stop(17, "Ambiguous inspected source.")
    node = nodes[0]
    probes = [p for p in devices["probes"] if p["device_id"] == node["maj:min"]]
    if len(probes) != 1 or probes[0]["blkid_returncode"] != 0:
        raise Stop(17, "Inspected signature is unavailable.")
    tags = probes[0]["tags"]
    source = {
        "uuid": tags.get("UUID"),
        "fstype": tags.get("TYPE"),
        "size_bytes": int(node["size"]),
        "pttype": node.get("pttype"),
        "node_type": node["type"],
    }
    return source, {n: _p_hash(b) for n, b in blobs.items()}


def persist_plan(report_dir, label):
    source, evidence = _p_evidence(report_dir)
    plan = {
        "schema_version": 1,
        "mode": "read-only",
        "label": label,
        "target": str(PERSIST_MOUNT_ROOT / (STATE_NAMESPACE + "-" + label)),
        "source": source,
        "evidence_sha256": evidence,
    }
    plan["sha256"] = _p_digest(plan)
    _p_validate(plan)
    return plan


def _p_validate(plan):
    if set(plan) != {
        "schema_version",
        "mode",
        "label",
        "target",
        "source",
        "evidence_sha256",
        "sha256",
    }:
        raise Stop(17, "Unexpected plan schema.")
    if plan["schema_version"] != 1 or plan["mode"] != "read-only":
        raise Stop(17, "Only version-1 read-only plans are supported.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", plan["label"]):
        raise Stop(17, "Label must be 1-32 lowercase letters/digits/hyphens.")
    if plan["target"] != str(
        PERSIST_MOUNT_ROOT / (STATE_NAMESPACE + "-" + plan["label"])
    ):
        raise Stop(
            17, "Only dedicated " + STATE_NAMESPACE + " mountpoints are supported."
        )
    s = plan["source"]
    if (
        set(s) != {"uuid", "fstype", "size_bytes", "pttype", "node_type"}
        or s["fstype"] not in PERSIST_OPTIONS
        or s["node_type"] not in ("disk", "part")
    ):
        raise Stop(
            17,
            "Only directly inspected ext4/NTFS disk or partition sources are supported.",
        )
    if not isinstance(s["uuid"], str) or not re.fullmatch(
        r"[A-Fa-f0-9-]{8,64}", s["uuid"]
    ):
        raise Stop(17, "Invalid filesystem UUID.")
    if type(s["size_bytes"]) is not int or s["size_bytes"] <= 0:
        raise Stop(17, "Invalid device size.")
    if _p_digest({k: v for k, v in plan.items() if k != "sha256"}) != plan["sha256"]:
        raise Stop(17, "Plan hash mismatch.")


def _p_block(plan):
    driver = "ntfs-3g" if plan["source"]["fstype"] == "ntfs" else "ext4"
    return (
        f"# BEGIN {STATE_NAMESPACE} {plan['sha256']}\nUUID={plan['source']['uuid']} {plan['target']} "
        f"{driver} {PERSIST_OPTIONS[plan['source']['fstype']]} 0 0\n"
        f"# END {STATE_NAMESPACE} {plan['sha256']}\n"
    ).encode()


def _p_trusted(path, allow_missing=False):
    path = _p_path_guard(path)
    for p in reversed([path] + list(path.parents)):
        if not p.exists() and allow_missing:
            continue
        s = p.lstat()
        if stat.S_ISLNK(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022:
            raise Stop(17, "Root-owned, non-writable trusted path required: " + str(p))


def _p_output_guard(node, paths):
    for requested in paths:
        p = _p_path_guard(requested)
        if p != p.resolve():
            raise Stop(17, "Output path traverses a symlink: " + str(p))
        while not p.exists():
            p = p.parent
        m = parsed(
            run(
                [
                    "findmnt",
                    "--json",
                    "--target",
                    str(p),
                    "--output",
                    "SOURCE,FSTYPE,MAJ:MIN",
                ]
            ),
            "output storage",
        )["filesystems"][0]
        source = block_id(m["source"].split("[", 1)[0])
        if source is None and m["fstype"] not in ("tmpfs", "ramfs"):
            raise Stop(17, "Cannot identify output backing storage.")
        todo, seen = [x for x in (source, m.get("maj:min")) if x], set()
        while todo:
            identity = todo.pop()
            if identity in seen:
                continue
            seen.add(identity)
            if identity == node["maj:min"]:
                raise Stop(17, "Transaction/report storage overlaps the data source.")
            sy = Path("/sys/dev/block") / identity
            if (sy / "slaves").exists():
                todo += [
                    (x / "dev").read_text().strip() for x in (sy / "slaves").iterdir()
                ]
            if (sy / "partition").exists():
                todo.append((sy.resolve().parent / "dev").read_text().strip())
            if (sy / "loop/backing_file").exists():
                b = os.stat(unescape((sy / "loop/backing_file").read_text().strip()))
                number = b.st_rdev if stat.S_ISBLK(b.st_mode) else b.st_dev
                todo.append(f"{os.major(number)}:{os.minor(number)}")


def _p_source(plan, allow_absent=False):
    source = plan["source"]
    inventory = parsed(
        run(
            [
                "lsblk",
                "--all",
                "--bytes",
                "--json",
                "--paths",
                "--output",
                "NAME,TYPE,SIZE,FSTYPE,UUID,PTTYPE,MAJ:MIN",
            ]
        ),
        "live inventory",
    )
    nodes = {n["maj:min"]: n for n in flatten(inventory["blockdevices"])}
    matches = []
    for n in nodes.values():
        if (
            n.get("children")
            or not int(n.get("size") or 0)
            or n["type"] in ("rom", "zram")
        ):
            continue
        r = run(["blkid", "-p", "-c", "/dev/null", "-o", "export", n["name"]])
        if r["returncode"] not in (0, 2) or (
            r["returncode"] == 2 and r["stderr"].strip()
        ):
            raise Stop(
                17,
                "Visible filesystem signatures are ambiguous/unreadable: " + n["name"],
            )
        tags = dict(
            line.split("=", 1) for line in r["stdout"].splitlines() if "=" in line
        )
        if tags.get("UUID", "").casefold() == source["uuid"].casefold():
            matches.append((n, tags))
    if not matches and allow_absent:
        if block_id("/dev/disk/by-uuid/" + source["uuid"]) is not None:
            raise Stop(
                17,
                "UUID link still names a device but its signature was not readable; absence is unproved.",
            )
        return None
    if len(matches) != 1:
        raise Stop(
            17, "Filesystem UUID is absent or duplicated; no mutation performed."
        )
    node, tags = matches[0]
    if (
        tags.get("TYPE") != source["fstype"]
        or int(node["size"]) != source["size_bytes"]
        or node.get("pttype") != source["pttype"]
        or node["type"] != source["node_type"]
    ):
        raise Stop(
            17,
            "Current filesystem type, size, partition table or device type differs from reviewed evidence.",
        )
    if block_id("/dev/disk/by-uuid/" + source["uuid"]) != node["maj:min"]:
        raise Stop(17, "UUID symlink identity mismatch.")
    return node


def _p_live(plan, report_dir, allow_owned_mount=False):
    _p_validate(plan)
    source, evidence = _p_evidence(report_dir)
    if source != plan["source"] or evidence != plan["evidence_sha256"]:
        raise Stop(17, "Inspection evidence changed.")
    if source["fstype"] == "ntfs" and not shutil.which("ntfs-3g"):
        raise Stop(17, "ntfs-3g is required; no fallback or installation is performed.")
    node = _p_source(plan)
    _p_output_guard(node, [PERSIST_FSTAB, PERSIST_ROOT, report_dir])
    _p_trusted(PERSIST_FSTAB)
    _p_trusted(PERSIST_ROOT, True)
    target = Path(plan["target"])
    rows = _p_mounts(plan)
    if rows:
        # A mounted root belongs to the inspected filesystem. Its synthetic
        # NTFS permissions or foreign ext4 UID are not host-directory policy.
        _p_trusted(target.parent)
        if not allow_owned_mount:
            raise Stop(17, "Target is already mounted.")
        if not _p_match_mount(plan, node, rows):
            raise Stop(
                17, "Mounted source or read-only protections differ from the plan."
            )
    else:
        _p_trusted(target, True)
    if not allow_owned_mount:
        assert_unused(node)
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise Stop(17, "Target must be an empty directory.")
    return node


def _p_mounts(plan):
    return [
        r
        for r in proc_mounts(Path("/proc/self/mountinfo").read_text())
        if r["target"] == plan["target"]
    ]


def _p_match_mount(plan, node, rows, mount_id=None):
    if len(rows) != 1 or node is None or node.get("maj:min") is None:
        return False
    row = rows[0]
    return (
        block_id(row["source"]) == node["maj:min"]
        and {"ro", "nosuid", "nodev", "noexec"} <= set(row["vfs_options"])
        and "ro" in row["fs_options"]
        and (mount_id is None or row["id"] == mount_id)
    )


def _p_conflicts(plan, node, before):
    block = _p_block(plan)
    owned = before.count(block)
    if owned > 1:
        raise Stop(17, "Duplicate owned fstab blocks.")
    result = run(
        ["findmnt", "--fstab", "--evaluate", "--json", "--output", "SOURCE,TARGET"]
    )
    table = (
        {"filesystems": []}
        if result["returncode"] == 1
        and not result["stdout"].strip()
        and not result["stderr"].strip()
        else parsed(result, "fstab parser")
    )
    conflicts = [
        r
        for r in table.get("filesystems", [])
        if r["target"] == plan["target"] or block_id(r["source"]) == node["maj:min"]
    ]
    if len(conflicts) != owned:
        raise Stop(17, "Existing fstab source/target entry conflicts with this plan.")
    if PERSIST_FSTAB.read_bytes() != before:
        raise Stop(17, "fstab changed during verification.")
    unit = run(["systemd-escape", "--path", "--suffix=mount", plan["target"]])
    if unit["returncode"]:
        raise Stop(17, "systemd unit naming unavailable.")
    fragment = run(
        ["systemctl", "show", unit["stdout"].strip(), "-p", "FragmentPath", "--value"]
    )
    if fragment["returncode"] or (
        fragment["stdout"].strip()
        and not fragment["stdout"].strip().startswith("/run/systemd/generator")
    ):
        raise Stop(17, "Conflicting mount unit or unavailable systemd manager.")


def persist_verify(plan, report_dir):
    node = _p_live(plan, report_dir)
    before, _ = _p_read(PERSIST_FSTAB)
    _p_conflicts(plan, node, before)
    return {
        "schema_version": 1,
        "plan_sha256": plan["sha256"],
        "verified_at": time.time(),
        "fstab_sha256": _p_hash(before),
        "device_id": node["maj:min"],
        "device": node["name"],
        "review_required": True,
    }


def _p_atomic(path, expected, data):
    old, metadata = _p_read(path)
    if old != expected or metadata.st_nlink != 1:
        raise Stop(17, "Concurrent edit/hardlinked file; replacement refused.")
    fd, temporary = tempfile.mkstemp(
        prefix="." + STATE_NAMESPACE + "-", dir=path.parent
    )
    try:
        os.fchown(fd, metadata.st_uid, metadata.st_gid)
        os.fchmod(fd, stat.S_IMODE(metadata.st_mode))
        for name in os.listxattr(path, follow_symlinks=False):
            os.setxattr(fd, name, os.getxattr(path, name, follow_symlinks=False))
        with os.fdopen(fd, "wb") as f:
            fd = None
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        current, now = _p_read(path)
        if current != expected or (
            now.st_dev,
            now.st_ino,
            now.st_mtime_ns,
            now.st_ctime_ns,
        ) != (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        ):
            raise Stop(17, "Concurrent edit detected before atomic replacement.")
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        if fd is not None:
            os.close(fd)
        if os.path.exists(temporary):
            os.unlink(temporary)


def _p_store(path, value):
    data = json.dumps(value, sort_keys=True, indent=2).encode() + b"\n"
    if path.exists():
        _p_atomic(path, _p_read(path)[0], data)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _p_sync_directory(path.parent)


def _p_sync_directory(path):
    """Persist a newly created name, as well as the file's own contents."""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def _p_locked():
    if os.geteuid() != 0:
        raise Stop(17, "Persistence changes require root.")
    _p_trusted(PERSIST_ROOT, True)
    created = not PERSIST_ROOT.exists()
    PERSIST_ROOT.mkdir(mode=0o700, exist_ok=True)
    if created:
        _p_sync_directory(PERSIST_ROOT.parent)
    fd = os.open(PERSIST_ROOT / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _p_remove_preflight(plan, transaction, node):
    """Validate the removable block and current mount without changing either."""
    before, _ = _p_read(PERSIST_FSTAB)
    block = _p_block(plan)
    if before.count(block) > 1 or (
        before.count(block) == 0
        and (STATE_NAMESPACE + " " + plan["sha256"]).encode() in before
    ):
        raise Stop(15, "Owned fstab block changed; no cleanup attempted.")
    rows = _p_mounts(plan)
    if rows and not _p_match_mount(plan, node, rows, transaction.get("mount_id")):
        raise Stop(15, "Mounted resource ownership changed; rollback stopped.")
    after = before
    if before.count(block) == 1:
        if _p_hash(before) == transaction["written_sha256"]:
            backup = base64.b64decode(transaction["backup_base64"], validate=True)
            if _p_hash(backup) != transaction["backup_sha256"]:
                raise Stop(15, "Backup hash mismatch.")
            after = backup
        else:
            after = before.replace(block, b"", 1)
    elif block in before or (STATE_NAMESPACE + " " + plan["sha256"]).encode() in before:
        raise Stop(15, "Owned fstab block changed; no stale overwrite attempted.")
    return before, after, rows


def _p_remove(plan, transaction, node):
    before, after, rows = _p_remove_preflight(plan, transaction, node)
    if rows:
        if run(["umount", "--", plan["target"]])["returncode"] or _p_mounts(plan):
            raise Stop(15, "Owned mount is busy; rollback stopped.")
        before, after, rows = _p_remove_preflight(plan, transaction, node)
        if rows:
            raise Stop(15, "Target was remounted during rollback; stopped.")
    if before != after:
        _p_atomic(PERSIST_FSTAB, before, after)
    if run(["systemctl", "daemon-reload"])["returncode"]:
        raise Stop(15, "Configuration removed but daemon-reload failed.")
    target = Path(plan["target"])
    if transaction.get("created_target") and target.exists():
        _p_trusted(target)
        s = target.stat()
        if [s.st_dev, s.st_ino] != transaction.get("target_inode") or any(
            target.iterdir()
        ):
            raise Stop(15, "Created mount directory changed; left in place.")
        target.rmdir()


def _p_preview(plan, action, operation):
    return {
        "dry_run": True,
        "action": action,
        "operation": operation,
        "plan_sha256": plan["sha256"],
        "target": plan["target"],
        "would_use_fstab_block": _p_block(plan).decode(),
        "changes_made": False,
    }


def _p_apply_preflight(plan, verification, confirm_sha256, report_dir):
    _p_validate(plan)
    if (
        confirm_sha256 != plan["sha256"]
        or verification.get("plan_sha256") != plan["sha256"]
    ):
        raise Stop(17, "Exact reviewed plan hash and verification record are required.")
    node = _p_live(plan, report_dir, allow_owned_mount=True)
    record = PERSIST_ROOT / (plan["sha256"] + ".json")
    before, _ = _p_read(PERSIST_FSTAB)
    existing = json.loads(_p_read(record)[0]) if record.exists() else None
    if existing:
        if (
            existing.get("state") != "applied"
            or existing.get("plan") != plan
            or before.count(_p_block(plan)) != 1
        ):
            raise Stop(
                17,
                "Transaction or owned configuration changed; rollback/review before reapplying.",
            )
        _p_conflicts(plan, node, before)
        rows = _p_mounts(plan)
        if rows:
            if not _p_match_mount(plan, node, rows):
                raise Stop(17, "Owned mount differs from the plan; review required.")
            return node, record, before, existing, "noop"
        node = _p_live(plan, report_dir)
        target = Path(plan["target"])
        if not target.is_dir():
            raise Stop(
                17, "Reviewed mount directory is missing; rollback/review first."
            )
        s = target.stat()
        if [s.st_dev, s.st_ino] != existing.get("target_inode"):
            raise Stop(17, "Reviewed mount directory changed; rollback/review first.")
        return node, record, before, existing, "remount"
    if _p_block(plan) in before:
        raise Stop(
            17,
            "Owned-looking block exists without its transaction record; review required.",
        )
    if _p_hash(before) != verification.get("fstab_sha256"):
        raise Stop(17, "fstab changed since review; verify again.")
    node = _p_live(plan, report_dir)
    _p_conflicts(plan, node, before)
    return node, record, before, None, "apply"


def _p_mount(plan, node, transaction):
    driver = "ntfs-3g" if plan["source"]["fstype"] == "ntfs" else "ext4"
    result = run(
        [
            "mount",
            "-n",
            "-t",
            driver,
            "-o",
            PERSIST_OPTIONS[plan["source"]["fstype"]],
            "--source",
            "UUID=" + plan["source"]["uuid"],
            "--target",
            plan["target"],
        ]
    )
    rows = _p_mounts(plan)
    if _p_match_mount(plan, node, rows):
        transaction["mount_id"] = rows[0]["id"]
    else:
        raise Stop(18, "Read-only source/mount verification failed.")
    if result["returncode"]:
        raise Stop(18, "Reviewed read-only mount failed.")


def _p_remount(plan, node, record, before, existing):
    tx = dict(existing)
    tx.pop("mount_id", None)
    try:
        if run(["systemctl", "daemon-reload"])["returncode"]:
            raise Stop(18, "daemon-reload failed.")
        _p_mount(plan, node, tx)
        if PERSIST_FSTAB.read_bytes() != before:
            raise Stop(18, "fstab changed during remount.")
        tx["source_id"] = node["maj:min"]
        _p_store(record, tx)
        return dict(tx, remounted=True)
    except BaseException as original:
        mask = signal.pthread_sigmask(
            signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
        )
        try:
            rows = _p_mounts(plan)
            if rows:
                if not _p_match_mount(plan, node, rows, tx.get("mount_id")):
                    raise Stop(15, "Remount ownership changed; cleanup stopped.")
                if run(["umount", "--", plan["target"]])["returncode"] or _p_mounts(
                    plan
                ):
                    raise Stop(15, "Attempted remount is busy; cleanup stopped.")
        except BaseException as recovery:
            tx.update(
                state="recovery_required",
                failure=str(original),
                recovery_failure=str(recovery),
            )
            _p_store(record, tx)
            raise Stop(
                15, "Remount failed; cleanup requires review: " + str(recovery)
            ) from original
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        raise Stop(
            18, "Remount failed; existing configuration preserved: " + str(original)
        ) from original


def persist_apply(plan, verification, confirm_sha256, report_dir, dry_run=False):
    # Run the same preflight for preview and execution. Check output storage
    # before creating the lock, then recheck current state while holding it.
    checked = _p_apply_preflight(plan, verification, confirm_sha256, report_dir)
    if dry_run:
        return _p_preview(plan, "apply", checked[4])
    with _p_locked():
        node, record, before, existing, operation = _p_apply_preflight(
            plan, verification, confirm_sha256, report_dir
        )
        if operation == "noop":
            return dict(existing, idempotent=True)
        if operation == "remount":
            return _p_remount(plan, node, record, before, existing)
        target = Path(plan["target"])
        created = not target.exists()
        after = (
            before
            + (b"" if not before or before.endswith(b"\n") else b"\n")
            + _p_block(plan)
        )
        tx = {
            "schema_version": 1,
            "state": "prepared",
            "plan": plan,
            "source_id": node["maj:min"],
            "backup_base64": base64.b64encode(before).decode(),
            "backup_sha256": _p_hash(before),
            "written_sha256": _p_hash(after),
            "created_target": created,
            "target_inode": None,
        }
        _p_store(record, tx)
        try:
            if created:
                target.mkdir(mode=0o755)
            s = target.stat()
            tx["target_inode"] = [s.st_dev, s.st_ino]
            _p_store(record, tx)
            _p_atomic(PERSIST_FSTAB, before, after)
            if run(["systemctl", "daemon-reload"])["returncode"]:
                raise Stop(18, "daemon-reload failed.")
            _p_mount(plan, node, tx)
            if PERSIST_FSTAB.read_bytes() != after:
                raise Stop(18, "fstab changed during apply; recovering owned block.")
            tx["state"] = "applied"
            _p_store(record, tx)
            return tx
        except BaseException as original:
            mask = signal.pthread_sigmask(
                signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}
            )
            try:
                _p_remove(plan, tx, node)
                tx.update(state="recovered", failure=str(original))
                _p_store(record, tx)
            except BaseException as recovery:
                tx.update(
                    state="recovery_required",
                    failure=str(original),
                    recovery_failure=str(recovery),
                )
                _p_store(record, tx)
                raise Stop(
                    15, "Apply failed; recovery requires review: " + str(recovery)
                ) from original
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            raise Stop(
                18, "Apply failed; owned changes recovered: " + str(original)
            ) from original


def _p_rollback_guard(plan, report_dir):
    node = _p_source(plan, allow_absent=True)
    if node is None:
        if _p_mounts(plan):
            raise Stop(
                17,
                "Reviewed UUID is absent but target is mounted; rollback requires review.",
            )
    else:
        _p_output_guard(node, [PERSIST_FSTAB, PERSIST_ROOT, report_dir])
    return node


def persist_rollback(plan, confirm_sha256, report_dir, dry_run=False):
    _p_validate(plan)
    if confirm_sha256 != plan["sha256"]:
        raise Stop(17, "Exact reviewed plan hash is required for rollback.")
    record = PERSIST_ROOT / (plan["sha256"] + ".json")
    _p_trusted(PERSIST_FSTAB)
    _p_trusted(record)
    ledger, _ = _p_read(record)
    tx = json.loads(ledger)
    if tx.get("plan") != plan:
        raise Stop(17, "Stored transaction does not match reviewed plan.")
    if tx.get("state") == "rolled_back":
        return (
            _p_preview(plan, "rollback", "noop")
            if dry_run
            else dict(tx, idempotent=True)
        )
    node = _p_rollback_guard(
        plan, report_dir
    )  # No lock/state write before current UUID/output checks.
    if dry_run:
        current = dict(tx)
        current.pop("mount_id", None)
        _p_remove_preflight(plan, current, node)
        return _p_preview(plan, "rollback", "rollback")
    with _p_locked():
        if _p_read(record)[0] != ledger:
            raise Stop(17, "Transaction changed during review; retry rollback.")
        node = _p_rollback_guard(plan, report_dir)
        # Explicit rollback owns the reviewed UUID+target even after a reboot/remount;
        # automatic failure recovery retains the stricter captured mount-ID check.
        current = dict(tx)
        current.pop("mount_id", None)
        try:
            _p_remove(plan, current, node)
        except BaseException as error:
            tx.update(state="rollback_incomplete", rollback_error=str(error))
            _p_store(record, tx)
            raise
        tx["state"] = "rolled_back"
        _p_store(record, tx)
        return tx


def self_test(args):
    """In-file regression suite. Fixtures never run mount/device mutations."""
    import types
    import textwrap
    import unittest
    from unittest.mock import patch

    SCRIPT = Path(__file__).resolve()
    SOURCE = SCRIPT.read_text(encoding="utf-8")
    tree = ast.parse(SOURCE)
    selected_nodes = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name
        in (
            "clean",
            "issue",
            "unescape",
            "proc_mounts",
            "owns_loop",
            "cleanup_inspection",
        )
    ]
    code = compile(
        ast.Module(body=selected_nodes, type_ignores=[]),
        str(SCRIPT) + ":cleanup",
        "exec",
    )

    class InspectorTests(unittest.TestCase):
        def setUp(self):
            self.t = tempfile.TemporaryDirectory()
            self.p = Path(self.t.name)
            self.env = patch.dict(
                os.environ,
                {
                    "HOLD_MOUNT": "0",
                    "DEBUG": "0",
                    "TARGET": "",
                    "TOP_N": "20",
                    "HASH_COUNT": "50",
                },
            )
            self.env.start()
            self.ns = {"__name__": "fixture_inspector", "__file__": str(SCRIPT)}
            exec(compile(SOURCE, str(SCRIPT), "exec"), self.ns)
            mount = self.p / "target"
            mount.mkdir()
            raw = self.p / "raw"
            raw.mkdir()
            self.ns.update(
                OUT=self.p,
                RAW=raw,
                MNT=mount,
                target_dev=mount.stat().st_dev,
                target_fs="ext4",
                TOP=20,
                HASHES=50,
                log=lambda *a, **kw: None,
                progress=lambda *a, **kw: None,
            )
            self.m = mount

        def tearDown(self):
            self.env.stop()
            self.t.cleanup()

        def file(self, rel, data=b"content"):
            p = self.m / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            return p

        def rows(self, root, scope="Users/Kaptain"):
            result = self.ns["scan"](root, scope)
            self.ns["top"] = [
                x[2] for x in sorted(self.ns["global_heap"], reverse=True)
            ]
            return result

        def test_registry_escaping_and_hex(self):
            v = self.ns["registry_values"](
                '"ProductName"="Windows 10 Pro"\n"UBR"=dword:00001abc\n"BuildLabEx"="a\\\\b\\"c"\n"CurrentBuild"="26100"\n'
            )
            self.assertEqual(v["UBR"], 0x1ABC)
            self.assertEqual(v["BuildLabEx"], 'a\\b"c')
            self.assertEqual(v["CurrentBuild"], "26100")
            self.assertIsNone(v["EditionID"])

        def test_empty_standard_folder_and_mixed_root(self):
            root = self.m / "Users/Kaptain"
            (root / "Downloads").mkdir(parents=True)
            self.file("Users/Kaptain/NTUSER.DAT")
            self.file("Users/Kaptain/note.txt")
            result = self.rows(root)
            self.assertEqual(result["standard_folders"]["Downloads"]["files"], 0)
            self.assertIsNone(result["standard_folders"]["Documents"])
            self.assertEqual(result["folders"]["."]["category"], "mixed")
            self.assertEqual(len(self.ns["top"]), 1)

        def test_inventory_scope_and_links(self):
            self.file("Users/Kaptain/OneDrive/Documents/a.txt")
            self.file("Users/Kaptain/Custom/b.txt")
            self.file("Users/Kaptain/AppData/cache", b"cache" * 20)
            self.file("Users/Default/default.txt", b"os" * 100)
            self.file("Windows/System32/system.bin", b"os" * 100)
            self.file("root-saved.txt")
            (self.m / "Users/Kaptain/link").symlink_to(self.p)
            (self.m / "alias").symlink_to(self.p)
            self.ns["inventory_users"]()
            paths = [x[2]["path"] for x in self.ns["global_heap"]]
            self.assertIn("/Users/Kaptain/OneDrive/Documents/a.txt", paths)
            self.assertIn("/Users/Kaptain/Custom/b.txt", paths)
            self.assertIn("/root-saved.txt", paths)
            self.assertNotIn("/Users/Default/default.txt", paths)
            self.assertFalse(any("System32" in x or "AppData" in x for x in paths))
            self.assertTrue(self.ns["users"]["skipped_entries"])

        def test_case_collision_is_not_absence(self):
            (self.m / "Windows").mkdir()
            (self.m / "WINDOWS").mkdir()
            self.assertIsNone(self.ns["resolve_ci"]("Windows"))
            self.assertEqual(self.ns["lookups"]["Windows"][1]["status"], "ambiguous")
            self.assertEqual(self.ns["state"]["issues"][-1]["code"], 14)

        def test_unreadable_is_not_absence(self):
            real = Path.iterdir

            def fail(p):
                if p == self.m:
                    raise OSError(errno.EIO, "synthetic read failure")
                return real(p)

            with patch.object(Path, "iterdir", fail):
                self.assertIsNone(self.ns["resolve_ci"]("Windows"))
            self.assertEqual(self.ns["lookups"]["Windows"][1]["status"], "unreadable")

        def test_windows_fields_and_separate_boot_assessment(self):
            header = b"regf" + struct.pack("<II", 1, 1) + bytes(20)
            self.file("WINDOWS/system32/config/SOFTWARE", header)
            self.file("WINDOWS/system32/winload.efi")

            def fake_run(argv, **kw):
                self.assertEqual(argv[0], "hivexsh")
                self.assertNotIn("-w", argv)
                return {
                    "returncode": 0,
                    "stdout": '"ProductName"="Windows 10 Pro"\n"CurrentBuild"="26100"\n"CurrentVersion"="6.3"\n"UBR"=dword:00000010\n',
                    "stderr": "",
                }

            self.ns["run"] = fake_run
            with patch.object(self.ns["shutil"], "which", return_value="/fake/hivexsh"):
                self.ns["examine_windows"]()
            w = self.ns["windows"]
            self.assertTrue(w["version_verified"])
            self.assertFalse(w["bcd_on_target"])
            self.assertEqual(w["bootability"], "not_tested")
            self.assertEqual(w["version_identity"]["build"], "26100")
            self.assertFalse(w["version_identity"]["marketing_name_inferred"])

        def test_registry_unavailable_keeps_degraded_status(self):
            self.file(
                "Windows/System32/config/SOFTWARE",
                b"regf" + struct.pack("<II", 1, 1) + bytes(20),
            )
            with patch.object(self.ns["shutil"], "which", return_value=None):
                self.ns["examine_windows"]()
            self.assertFalse(self.ns["windows"]["version_verified"])
            self.assertTrue(any(i["code"] == 12 for i in self.ns["state"]["issues"]))

        def test_hive_header_error_does_not_abort_user_inventory(self):
            self.file(
                "Windows/System32/config/SOFTWARE",
                b"regf" + struct.pack("<II", 1, 1) + bytes(20),
            )
            self.file("Users/Kaptain/Documents/saved.txt")
            with patch.object(
                os, "read", side_effect=OSError(errno.EIO, "synthetic hive error")
            ):
                with patch.object(self.ns["shutil"], "which", return_value=None):
                    self.ns["examine_windows"]()
            self.ns["inventory_users"]()
            self.assertIn("hive_read_error", self.ns["windows"])
            self.assertTrue(self.ns["users"]["profiles"])
            self.assertTrue(any(i["code"] == 14 for i in self.ns["state"]["issues"]))

        def test_command_log_full_does_not_interrupt_cleanup_command_flow(self):
            real_open = Path.open

            def fake_open(p, *a, **kw):
                if p.name == "mount.log":
                    raise OSError(errno.ENOSPC, "synthetic report disk full")
                return real_open(p, *a, **kw)

            with patch.object(Path, "open", fake_open):
                r = self.ns["run"](
                    [sys.executable, "-c", 'print("fixture")'], "mount.log"
                )
            self.assertEqual(r["returncode"], 0)
            self.assertEqual(r["stdout"].strip(), "fixture")
            self.assertTrue(any(i["code"] == 14 for i in self.ns["state"]["issues"]))

        def test_hash_and_hardlink_and_empty(self):
            a = self.file("Users/Kaptain/a", b"abc")
            os.link(a, a.with_name("b"))
            self.file("Users/Kaptain/empty", b"")
            self.rows(a.parent)
            self.ns["hash_files"]()
            rows = self.ns["top"]
            self.assertEqual(sum(x["bytes_hashed"] for x in rows), 3)
            self.assertEqual(
                sum(x["hash_status"] == "verified_hardlink_same_inode" for x in rows), 1
            )
            self.assertTrue(all(x["sha256"] for x in rows))
            self.assertEqual(rows[-1]["sha256"], hashlib.sha256(b"").hexdigest())

        def test_changed_between_inventory_and_hash_rejected(self):
            a = self.file("Users/Kaptain/a", b"original")
            self.rows(a.parent)
            a.write_bytes(b"changed and larger")
            self.ns["hash_files"]()
            r = self.ns["top"][0]
            self.assertIsNone(r["sha256"])
            self.assertEqual(r["bytes_hashed"], 0)
            self.assertIn("changed since inventory", r["hash_status"])

        def test_final_symlink_replacement_rejected(self):
            a = self.file("Users/Kaptain/a")
            target = self.p / "outside"
            target.write_bytes(b"outside")
            self.rows(a.parent)
            a.unlink()
            a.symlink_to(target)
            self.ns["hash_files"]()
            self.assertIsNone(self.ns["top"][0]["sha256"])
            self.assertEqual(self.ns["top"][0]["bytes_hashed"], 0)

        def test_ntfs_offline_and_attribute_error(self):
            a = self.file("Users/Kaptain/a")
            self.rows(a.parent)
            self.ns["target_fs"] = "ntfs"
            with patch.object(os, "getxattr", return_value=struct.pack("=I", 0x1000)):
                self.ns["hash_files"]()
            self.assertEqual(
                self.ns["top"][0]["hash_status"], "skipped_ntfs_reparse_or_offline"
            )
            with patch.object(
                os, "getxattr", side_effect=OSError(errno.EIO, "synthetic")
            ):
                self.ns["hash_files"]()
            self.assertIn(
                "ntfs_attributes_unavailable", self.ns["top"][0]["hash_status"]
            )
            self.assertTrue(any(i["code"] == 14 for i in self.ns["state"]["issues"]))

        def test_utf8_json_csv_and_lossless_path_bytes(self):
            root = self.m / "Users/Kaptain"
            root.mkdir(parents=True)
            raw_path = os.fsencode(root) + b"/comma,\n-invalid-\xff"
            fd = os.open(raw_path, os.O_WRONLY | os.O_CREAT, 0o600)
            os.write(fd, b"test")
            os.close(fd)
            self.rows(root)
            self.ns["hash_files"]()
            self.ns["users"] = {"profiles": self.ns["top"]}
            self.ns["flush"]()
            json.loads((self.p / "users_summary.json").read_text(encoding="utf8"))
            with (self.p / "top_files.csv").open(newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                base64.b64decode(rows[0]["path_bytes_base64"]),
                b"/Users/Kaptain/comma,\n-invalid-\xff",
            )

        def test_mountinfo_octals(self):
            data = "42 1 7:0 / /tmp/a\\040b ro,nosuid,nodev,noexec - fuseblk /dev/loop0 ro,user_id=0\n"
            r = self.ns["proc_mounts"](data)[0]
            self.assertEqual(r["target"], "/tmp/a b")
            self.assertIn("ro", r["fs_options"])

        def test_allocation_signal_records_resource_before_delivery(self):
            tree = ast.parse(SOURCE)
            main = next(
                n
                for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "s3_mount"
            )
            start = next(
                i
                for i, n in enumerate(main.body)
                if isinstance(n, ast.Assign)
                and any(
                    isinstance(t, ast.Name) and t.id == "previous_mask"
                    for t in n.targets
                )
            )
            segment = ast.Module(body=main.body[start : start + 2], type_ignores=[])
            self.ns["selected"] = {"name": "/dev/fixture", "log-sec": 512}
            self.ns["flush"] = lambda: None
            real_run = self.ns["run"]

            def fake_run(argv, log=None):
                return real_run(
                    [
                        sys.executable,
                        "-c",
                        'import time; time.sleep(.2); print("/dev/loop999")',
                    ]
                )

            self.ns["run"] = fake_run
            old = signal.signal(
                signal.SIGTERM,
                lambda s, f: (_ for _ in ()).throw(
                    self.ns["Stop"](143, "fixture signal")
                ),
            )
            sender = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    f"import time,os,signal;time.sleep(.05);os.kill({os.getpid()},signal.SIGTERM)",
                ]
            )
            try:
                with self.assertRaises(self.ns["Stop"]):
                    exec(compile(segment, "allocation_fixture", "exec"), self.ns)
                self.assertEqual(self.ns["loop"], "/dev/loop999")
                self.assertEqual(self.ns["mountinfo"]["status"], "loop_allocated")
            finally:
                sender.wait()
                signal.signal(signal.SIGTERM, old)

        def test_scan_streams_entries_before_requesting_the_next(self):
            root = self.m / "Users/Kaptain"
            for name in ("one", "two", "three"):
                self.file("Users/Kaptain/" + name, name.encode())
            real_scandir, real_stat = os.scandir, os.stat
            pending, observed, iterators = {}, [], []
            case = self

            class CheckedIterator:
                def __init__(self, fd):
                    self.fd = fd
                    self.iterator = real_scandir(fd)
                    self.closed = False
                    iterators.append(self)

                def __enter__(self):
                    return self

                def __iter__(self):
                    return self

                def __next__(self):
                    case.assertNotIn(
                        self.fd, pending, "Entry was queued instead of inspected"
                    )
                    entry = next(self.iterator)
                    pending[self.fd] = entry.name
                    return entry

                def __exit__(self, kind, value, tb):
                    self.iterator.close()
                    self.closed = True

            def tracked_stat(path, *args, **kwargs):
                fd = kwargs.get("dir_fd")
                if fd in pending:
                    case.assertIs(kwargs.get("follow_symlinks"), False)
                    case.assertEqual(os.fspath(path), pending.pop(fd))
                    observed.append(os.fspath(path))
                return real_stat(path, *args, **kwargs)

            with patch.object(os, "scandir", CheckedIterator), patch.object(
                os, "stat", tracked_stat
            ):
                result = self.rows(root)
            self.assertEqual(result["files"], 3)
            self.assertCountEqual(observed, ["one", "two", "three"])
            self.assertEqual(pending, {})
            self.assertTrue(all(iterator.closed for iterator in iterators))
            self.assertEqual(result["errors"], 0)

        def test_scan_depth_limit_reports_partial_and_closes_bounded_iterators(self):
            root = self.m / "Users/Kaptain"
            root.mkdir(parents=True)
            cursor = root
            for _ in range(129):
                cursor = cursor / "d"
                cursor.mkdir()
            (cursor / "too-deep").write_bytes(b"not inventoried")
            self.file("Users/Kaptain/shallow", b"saved")
            real_scandir = os.scandir
            counters = {"active": 0, "peak": 0}
            iterators = []

            class TrackedIterator:
                def __init__(self, fd):
                    self.fd = fd
                    self.iterator = real_scandir(fd)
                    self.closed = False
                    counters["active"] += 1
                    counters["peak"] = max(counters["active"], counters["peak"])
                    iterators.append(self)

                def __enter__(self):
                    return self

                def __iter__(self):
                    return self

                def __next__(self):
                    return next(self.iterator)

                def __exit__(self, kind, value, tb):
                    self.iterator.close()
                    self.closed = True
                    counters["active"] -= 1

            with patch.object(os, "scandir", TrackedIterator):
                result = self.rows(root)
            self.assertEqual(result["traversal_depth_limit"], 128)
            self.assertEqual(result["skipped_depth_limit"], 1)
            self.assertEqual(result["errors"], 1)
            self.assertEqual(result["files"], 1)
            self.assertEqual(result["logical_bytes"], 5)
            self.assertEqual(counters["active"], 0)
            self.assertLessEqual(counters["peak"], 128)
            self.assertTrue(all(iterator.closed for iterator in iterators))
            self.assertIn("depth limit 128", self.ns["scan_errors"][-1]["error"])
            for fd in {iterator.fd for iterator in iterators}:
                with self.assertRaises(OSError) as raised:
                    os.fstat(fd)
                self.assertEqual(raised.exception.errno, errno.EBADF)

        def test_scan_iterators_close_on_iteration_error_and_interrupt(self):
            root = self.m / "Users/Kaptain"
            self.file("Users/Kaptain/nested/unread", b"saved")
            nested_inode = (root / "nested").stat().st_ino
            real_scandir = os.scandir

            for kind in ("io", "stop", "keyboard"):
                with self.subTest(kind=kind):
                    iterators = []
                    stop = self.ns["Stop"]

                    class FailingIterator:
                        def __init__(self, fd):
                            self.fd = fd
                            self.iterator = real_scandir(fd)
                            self.fails = os.fstat(fd).st_ino == nested_inode
                            self.closed = False
                            iterators.append(self)

                        def __enter__(self):
                            return self

                        def __iter__(self):
                            return self

                        def __next__(self):
                            if self.fails:
                                if kind == "io":
                                    raise OSError(
                                        errno.EIO, "synthetic directory iteration error"
                                    )
                                if kind == "stop":
                                    raise stop(130, "synthetic signal interruption")
                                raise KeyboardInterrupt()
                            return next(self.iterator)

                        def __exit__(self, kind, value, tb):
                            self.iterator.close()
                            self.closed = True

                    with patch.object(os, "scandir", FailingIterator):
                        if kind == "io":
                            result = self.rows(root)
                            self.assertEqual(result["errors"], 1)
                            self.assertEqual(result["files"], 0)
                        else:
                            with self.assertRaises(
                                stop if kind == "stop" else KeyboardInterrupt
                            ):
                                self.rows(root)
                    self.assertTrue(all(iterator.closed for iterator in iterators))
                    self.assertEqual(len(iterators), 2)
                    for fd in {iterator.fd for iterator in iterators}:
                        with self.assertRaises(OSError) as raised:
                            os.fstat(fd)
                        self.assertEqual(raised.exception.errno, errno.EBADF)

        def test_scan_rejects_directory_replaced_by_symlink_before_open(self):
            root = self.m / "Users/Kaptain"
            victim = root / "replace-me"
            victim.mkdir(parents=True)
            outside = self.p / "outside"
            outside.mkdir()
            (outside / "secret").write_bytes(b"must not enumerate")
            real_open = os.open

            def replace_then_open(path, flags, *args, **kwargs):
                if path == "replace-me" and kwargs.get("dir_fd") is not None:
                    victim.rmdir()
                    victim.symlink_to(outside, target_is_directory=True)
                return real_open(path, flags, *args, **kwargs)

            with patch.object(os, "open", replace_then_open):
                result = self.rows(root)
            self.assertEqual(result["files"], 0)
            self.assertEqual(result["errors"], 1)
            self.assertEqual(result["largest_files"], [])

        def test_scan_skips_a_child_from_a_different_device(self):
            root = self.m / "Users/Kaptain"
            (root / "foreign").mkdir(parents=True)
            real_stat, real_open = os.stat, os.open
            opened = []

            def foreign_stat(path, *args, **kwargs):
                if path == "foreign" and kwargs.get("dir_fd") is not None:
                    return types.SimpleNamespace(
                        st_dev=self.ns["target_dev"] + 1, st_mode=stat.S_IFDIR
                    )
                return real_stat(path, *args, **kwargs)

            def tracked_open(path, *args, **kwargs):
                opened.append(path)
                return real_open(path, *args, **kwargs)

            with patch.object(os, "stat", foreign_stat), patch.object(
                os, "open", tracked_open
            ):
                result = self.rows(root)
            self.assertEqual(result["skipped_special"], 1)
            self.assertEqual(result["files"], 0)
            self.assertNotIn("foreign", opened)

        def test_scan_owns_directory_fd_before_pending_signal_delivery(self):
            root = self.m / "Users/Kaptain"
            root.mkdir(parents=True)
            real_open = os.open
            opened, masks = [], []

            def tracked_open(*args, **kwargs):
                fd = real_open(*args, **kwargs)
                opened.append(fd)
                return fd

            def pending_signal(how, mask):
                masks.append((how, mask))
                if how == signal.SIG_BLOCK:
                    return set()
                raise self.ns["Stop"](130, "pending signal delivered after allocation")

            with patch.object(os, "open", tracked_open), patch.object(
                signal, "pthread_sigmask", pending_signal
            ):
                with self.assertRaises(self.ns["Stop"]) as raised:
                    self.rows(root)
            self.assertEqual(raised.exception.code, 130)
            self.assertEqual(len(opened), 1)
            self.assertEqual(masks[0][0], signal.SIG_BLOCK)
            self.assertEqual(masks[1][0], signal.SIG_SETMASK)
            with self.assertRaises(OSError) as closed:
                os.fstat(opened[0])
            self.assertEqual(closed.exception.errno, errno.EBADF)

    def scenario(
        name,
        *,
        active=True,
        held=False,
        completed=True,
        verified=True,
        mount_id="61",
        current_id="61",
        source_device="/dev/loop9",
        backing_device="/dev/mocksource1",
        backing_exists=True,
        loop_id="7:9",
        fail_unmount=False,
        pending_detach=False,
        prior_rc=0,
        counter_change=False,
        stacked=False,
        expected_calls=("umount", "detach"),
        expected_rc=0,
        expected_retained=False,
        expected_cleanup=0,
    ):
        with tempfile.TemporaryDirectory(prefix="inspect-cleanup-mock-") as temp:
            root = Path(temp)
            mountpoint = root / "report" / "target"
            mountpoint.mkdir(parents=True)
            mount_table = root / "proc" / "self" / "mountinfo"
            mount_table.parent.mkdir(parents=True)
            sys_base = root / "sys" / "dev" / "block"
            backing_file = sys_base / str(loop_id) / "loop" / "backing_file"
            backing_file.parent.mkdir(parents=True)
            if backing_exists:
                backing_file.write_text(backing_device + "\n")
            row = (
                f"{current_id} 1 7:9 / {mountpoint} ro,nosuid,nodev,noexec "
                f"- ext4 {source_device} ro,noload\n"
            )
            mount_table.write_text(
                row + (row.replace(current_id + " ", "99 ", 1) if stacked else "")
                if active
                else ""
            )
            calls, reports = [], {}
            ids = {
                "/dev/loop9": loop_id,
                "/dev/loop99": "7:99",
                "/dev/mocksource1": "8:33",
                "/dev/replacement1": "8:34",
            }

            def fake_path(value):
                if str(value) == "/proc/self/mountinfo":
                    return mount_table
                if str(value) == "/sys/dev/block":
                    return sys_base
                raise AssertionError("Unexpected host path: " + str(value))

            def fake_run(argv, log=None, **kw):
                argv = list(map(str, argv))
                if argv == ["umount", "--", str(mountpoint)]:
                    calls.append("umount")
                    rc = 32 if fail_unmount else 0
                    if rc == 0:
                        mount_table.write_text("")
                elif argv == ["losetup", "--detach", "/dev/loop9"]:
                    calls.append("detach")
                    rc = 0
                    if not pending_detach:
                        backing_file.unlink(missing_ok=True)
                else:
                    raise AssertionError("Unexpected command: " + repr(argv))
                return {"returncode": rc, "stdout": "", "stderr": ""}

            namespace = {
                "Path": fake_path,
                "re": re,
                "dt": dt,
                "shlex": shlex,
                "signal": types.SimpleNamespace(
                    SIGINT=2, SIGTERM=15, SIGHUP=1, SIG_IGN=1, signal=lambda *args: None
                ),
                "time": types.SimpleNamespace(sleep=lambda delay: None),
                "HOLD": held,
                "verified": verified,
                "completed": completed,
                "selected": {"name": "/dev/mocksource1", "maj:min": "8:33"},
                "loop": "/dev/loop9",
                "mount_id": mount_id,
                "MNT": mountpoint,
                "run": fake_run,
                "block_id": lambda value: ids.get(str(value)),
                "devices": {
                    "write_counters_before": {
                        "writes_completed": 0,
                        "sectors_written": 0,
                    }
                },
                "counters": lambda node: {
                    "writes_completed": int(counter_change),
                    "sectors_written": int(counter_change),
                },
                "mountinfo": {
                    "mountpoint": str(mountpoint),
                    "loop_device": "/dev/loop9",
                },
                "state": {"stage": "mock", "issues": []},
                "rc": prior_rc,
                "flush": lambda: None,
                "text": lambda filename, value: reports.__setitem__(filename, value),
                "print": lambda *args, **kwargs: None,
            }
            exec(code, namespace)
            namespace["rc"] = namespace["cleanup_inspection"](prior_rc)
            observed = {
                "calls": calls,
                "rc": namespace["rc"],
                "retained": namespace["mountinfo"]["retained"],
                "cleanup_commands": namespace["mountinfo"]["cleanup_commands"],
                "issues": namespace["state"]["issues"],
            }
            errors = []
            if calls != list(expected_calls):
                errors.append(f"calls {calls!r} != {list(expected_calls)!r}")
            if namespace["rc"] != expected_rc:
                errors.append(f'rc {namespace["rc"]} != {expected_rc}')
            if namespace["mountinfo"]["retained"] != expected_retained:
                errors.append("retained mismatch")
            if len(namespace["mountinfo"]["cleanup_commands"]) != expected_cleanup:
                errors.append("cleanup command count mismatch")
            return {
                "name": name,
                "pass": not errors,
                "errors": errors,
                "observed": observed,
            }

    class CleanupTests(unittest.TestCase):
        """Every ownership branch exercises the shipped cleanup function."""

    def add_cleanup_case(name, options):
        def check(self):
            result = scenario(name, **options)
            self.assertTrue(result["pass"], result)

        setattr(CleanupTests, "test_" + name, check)

    for name, options in [
        ("normal_unmount_and_detach", {}),
        (
            "hold_verified_complete",
            {
                "held": True,
                "expected_calls": (),
                "expected_retained": True,
                "expected_cleanup": 2,
            },
        ),
        (
            "replacement_mount_id_refused",
            {
                "current_id": "62",
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
        (
            "replacement_mount_source_refused",
            {
                "source_device": "/dev/loop99",
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
        (
            "replacement_loop_backing_refused",
            {
                "active": False,
                "backing_device": "/dev/replacement1",
                "expected_calls": (),
                "expected_rc": 15,
            },
        ),
        (
            "mount_failed_loop_cleanup",
            {
                "active": False,
                "verified": False,
                "completed": False,
                "mount_id": None,
                "prior_rc": 11,
                "expected_calls": ("detach",),
                "expected_rc": 11,
            },
        ),
        (
            "mount_failed_but_mount_present",
            {
                "verified": False,
                "completed": False,
                "mount_id": None,
                "prior_rc": 11,
                "expected_rc": 11,
            },
        ),
        (
            "interrupted_after_allocation",
            {
                "active": False,
                "verified": False,
                "completed": False,
                "mount_id": None,
                "prior_rc": 143,
                "expected_calls": ("detach",),
                "expected_rc": 143,
            },
        ),
        (
            "pending_detach_reported",
            {
                "active": False,
                "pending_detach": True,
                "expected_calls": ("detach",),
                "expected_rc": 15,
            },
        ),
        (
            "failed_unmount_retains_owned_resources",
            {
                "fail_unmount": True,
                "expected_calls": ("umount",),
                "expected_rc": 15,
                "expected_retained": True,
                "expected_cleanup": 2,
            },
        ),
        (
            "missing_loop_identity_refused",
            {
                "source_device": "tmpfs",
                "loop_id": None,
                "backing_exists": False,
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
        (
            "stacked_mounts_refused",
            {
                "stacked": True,
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
        (
            "loop_already_gone",
            {"active": False, "backing_exists": False, "expected_calls": ()},
        ),
        (
            "source_write_counter_change_reported",
            {"counter_change": True, "expected_rc": 16},
        ),
        (
            "hold_incomplete_does_not_retain",
            {
                "held": True,
                "completed": False,
                "verified": False,
                "prior_rc": 11,
                "expected_rc": 11,
            },
        ),
        (
            "hold_replacement_mount_refused",
            {
                "held": True,
                "current_id": "62",
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
        (
            "active_replacement_loop_backing_refused",
            {
                "backing_device": "/dev/replacement1",
                "expected_calls": (),
                "expected_rc": 15,
                "expected_retained": True,
            },
        ),
    ]:
        add_cleanup_case(name, options)

    class ProjectConfigTests(unittest.TestCase):
        """A rename updates identity while preserving the storage contract."""

        def setUp(self):
            self.temp = tempfile.TemporaryDirectory(prefix="tool-config-test-")
            self.root = Path(self.temp.name) / "installed package"
            (self.root / "config").mkdir(parents=True)
            (self.root / "src").mkdir()
            (self.root / "bin").mkdir()
            self.brand = json.loads(json.dumps(PROJECT["brand"]))
            self.defaults = json.loads(json.dumps(PROJECT["defaults"]))
            self.script = self.root / "src/tool.py"
            self.script.write_text(SOURCE, encoding="utf-8")
            shutil.copy2(PROJECT_ROOT / "bin/tool", self.root / "bin/tool")
            self.write_config()

        def tearDown(self):
            self.temp.cleanup()

        def write_config(self):
            for name, value in (("brand", self.brand), ("defaults", self.defaults)):
                (self.root / "config" / (name + ".json")).write_text(
                    json.dumps(value), encoding="utf-8"
                )

        def cli(self, *args, **kwargs):
            return subprocess.run(
                [sys.executable, "-I", str(self.script)] + list(args),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                timeout=10,
                **kwargs,
            )

        def test_one_name_derives_display_command_package_and_repository(self):
            old = load_project_config(self.root)
            self.brand["name"] = "Fixture Reach"
            self.write_config()
            changed = load_project_config(self.root)
            self.assertEqual(changed["display_name"], "Fixture Reach")
            self.assertEqual(changed["command"], "fixture-reach")
            self.assertTrue(changed["package_name"].endswith("fixture-reach"))
            self.assertEqual(
                changed["repository"], changed["publisher"] + "/fixture-reach"
            )
            for key in (
                "state_namespace",
                "report_prefix",
                "version",
                "python_minimum",
                "node_minimum",
            ):
                self.assertEqual(changed[key], old[key])

        def test_scoped_package_keeps_the_short_executable(self):
            self.brand["name"] = "Fixture Reach"
            for scope in ("fixture-lab", "@fixture-lab"):
                with self.subTest(scope=scope):
                    self.defaults["distribution"]["npm_scope"] = scope
                    self.write_config()
                    project = load_project_config(self.root)
                    self.assertEqual(
                        project["package_name"], "@fixture-lab/fixture-reach"
                    )
                    self.assertEqual(project["command"], "fixture-reach")

        def test_invalid_product_names_are_refused(self):
            for name in (
                "",
                "x",
                "../drive",
                "a/b",
                "evil\nname",
                "x;exit",
                "-bad",
                " bad",
                "bad ",
                "drivé",
                "a" * 49,
                42,
            ):
                with self.subTest(name=name):
                    self.brand["name"] = name
                    self.write_config()
                    with self.assertRaisesRegex(ValueError, "brand.name"):
                        load_project_config(self.root)

        def test_publication_record_tracks_the_exact_name_and_version(self):
            project = load_project_config(self.root)
            self.defaults["distribution"]["published_release"] = None
            self.write_config()
            self.assertFalse(load_project_config(self.root)["registry_published"])
            coordinate = project["package_name"] + "@" + project["version"]
            self.defaults["distribution"]["published_release"] = coordinate
            self.write_config()
            recorded = load_project_config(self.root)
            self.assertTrue(recorded["registry_published"])
            self.assertEqual(recorded["published_release"], coordinate)
            self.brand["name"] = "Unpublished Fixture"
            self.write_config()
            renamed = load_project_config(self.root)
            self.assertFalse(renamed["registry_published"])
            self.assertEqual(renamed["published_release"], coordinate)
            self.assertEqual(renamed["state_namespace"], project["state_namespace"])
            self.brand["name"] = project["name"]
            self.defaults["version"] = (
                "99.0.0" if project["version"] != "99.0.0" else "100.0.0"
            )
            self.write_config()
            self.assertFalse(load_project_config(self.root)["registry_published"])

        def test_publication_record_supports_and_distinguishes_scopes(self):
            self.brand["name"] = "Fixture Reach"
            self.defaults["distribution"]["npm_scope"] = "@fixture-lab"
            self.defaults["distribution"]["published_release"] = (
                "@fixture-lab/fixture-reach@" + self.defaults["version"]
            )
            self.write_config()
            self.assertTrue(load_project_config(self.root)["registry_published"])
            self.defaults["distribution"]["npm_scope"] = "@another-lab"
            self.write_config()
            self.assertFalse(load_project_config(self.root)["registry_published"])

        def test_publication_record_refuses_non_exact_coordinates(self):
            for value in (
                True,
                False,
                1,
                {},
                "",
                "fixture",
                "fixture@latest",
                "fixture@^1.0.0",
                "fixture@1.0",
                "fixture@01.0.0",
                "fixture@1.0.0-01",
                "fixture@1.0.0-beta..1",
                "@scope@1.0.0",
                "@scope/name@1.0.0\n",
                "@scope/name@1.0.0 extra",
                "fixture@1.0.0 || 2.0.0",
            ):
                with self.subTest(value=value):
                    self.defaults["distribution"]["published_release"] = value
                    self.write_config()
                    with self.assertRaisesRegex(ValueError, "published_release"):
                        load_project_config(self.root)

        def test_invalid_technical_configuration_is_refused(self):
            original = json.loads(json.dumps(self.defaults))
            cases = [
                ("schema_version", None, True),
                ("version", None, "release latest"),
                ("runtime", "python_minimum", "3.7"),
                ("runtime", "node_minimum", "22;sh"),
                ("storage", "namespace", "../escape"),
                ("storage", "report_prefix", "/tmp/escape"),
                ("distribution", "npm_scope", "@@invalid"),
                ("distribution", "npm_registry", "http://registry.example"),
                ("distribution", "published_release", False),
            ]
            for section, key, value in cases:
                with self.subTest(section=section, key=key):
                    self.defaults = json.loads(json.dumps(original))
                    if key is None:
                        self.defaults[section] = value
                    else:
                        self.defaults[section][key] = value
                    self.write_config()
                    with self.assertRaises(ValueError):
                        load_project_config(self.root)

        def test_missing_malformed_duplicate_and_non_json_config_are_refused(self):
            path = self.root / "config/brand.json"
            path.unlink()
            with self.assertRaisesRegex(ValueError, "brand.json"):
                load_project_config(self.root)
            for content in (
                "{broken",
                "[]",
                '{"name":"One","name":"Two"}',
                '{"name":NaN}',
                b"\xff",
            ):
                with self.subTest(content=repr(content)):
                    path.write_bytes(
                        content if isinstance(content, bytes) else content.encode()
                    )
                    with self.assertRaises(ValueError):
                        load_project_config(self.root)

        def test_runtime_reads_installed_identity_without_regeneration(self):
            before = self.cli("--version")
            self.assertEqual(before.returncode, 0, before.stderr)
            self.brand["name"] = "Fixture Reach"
            self.write_config()
            after = self.cli("--version")
            self.assertEqual(after.returncode, 0, after.stderr)
            self.assertEqual(after.stdout.strip(), "fixture-reach " + VERSION)
            self.assertIn("STARTING | fixture-reach", after.stderr)
            help_result = self.cli("--help")
            self.assertEqual(help_result.returncode, 0, help_result.stderr)
            self.assertIn("usage: fixture-reach", help_result.stdout)
            ns = {"__name__": "fixture_identity", "__file__": str(self.script)}
            exec(compile(SOURCE, str(self.script), "exec"), ns)
            self.assertTrue(ns["REPORT_README"].startswith("Fixture Reach inspection"))
            self.assertEqual(ns["PERSIST_ROOT"], PERSIST_ROOT)
            self.assertEqual(ns["STATE_NAMESPACE"], STATE_NAMESPACE)

        def test_configuration_is_anchored_to_installation_not_cwd_or_environment(self):
            elsewhere = Path(self.temp.name) / "caller"
            (elsewhere / "config").mkdir(parents=True)
            (elsewhere / "config/brand.json").write_text("{broken", encoding="utf-8")
            environment = dict(
                os.environ,
                PROJECT_CONFIG=str(elsewhere),
                XDG_CONFIG_HOME=str(elsewhere),
            )
            result = self.cli("--version", cwd=elsewhere, env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), COMMAND + " " + VERSION)

        def test_print_launcher_is_one_absolute_line_and_can_launch_the_tool(self):
            result = self.cli("--print-launcher")
            self.assertEqual(result.returncode, 0, result.stderr)
            launcher = self.root / "bin/tool"
            self.assertEqual(result.stdout, str(launcher) + "\n")
            launched = subprocess.run(
                [result.stdout.rstrip("\n"), "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            self.assertEqual(launched.returncode, 0, launched.stderr)
            self.assertEqual(launched.stdout.strip(), COMMAND + " " + VERSION)
            combined = self.cli("--print-launcher", "inventory")
            self.assertEqual(combined.returncode, 13, combined.stderr)
            launcher.unlink()
            missing = self.cli("--print-launcher")
            self.assertEqual(missing.returncode, 12, missing.stderr)
            self.assertEqual(missing.stdout, "")

        def test_configuration_failures_leave_the_invoking_shell_running(self):
            path = self.root / "config/brand.json"
            for content in (None, "{broken"):
                with self.subTest(content=content):
                    if content is None:
                        path.unlink()
                    else:
                        path.write_text(content, encoding="utf-8")
                    command = shlex.join([str(self.root / "bin/tool"), "--version"])
                    command += "; status=$?; printf 'CHILD_STATUS=%s\\nPARENT_SURVIVED\\n' \"$status\""
                    result = subprocess.run(
                        ["/bin/sh", "-c", command],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("CHILD_STATUS=12", result.stdout)
                    self.assertIn("PARENT_SURVIVED", result.stdout)
                    self.assertIn("config/brand.json", result.stderr)
                    self.assertIn("ENDING | exit=12", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)

    class RuntimeTests(unittest.TestCase):
        def test_terminal_controls_are_escaped(self):
            value = terminal_safe("line\n\x1b]0;attack\x07\u202e")
            self.assertNotIn("\x1b", value)
            self.assertNotIn("\n", value)
            self.assertNotIn("\u202e", value)

        def test_command_pipe_failure_reaps_owned_child(self):
            from unittest.mock import Mock

            child = Mock()
            child.poll.return_value = None
            child.communicate.side_effect = OSError(errno.EIO, "synthetic pipe failure")
            with patch.object(subprocess, "Popen", return_value=child):
                result = run(["owned-fixture"])
            self.assertEqual(result["returncode"], 127)
            child.terminate.assert_called_once_with()
            child.wait.assert_called_once_with(timeout=2)
            child.kill.assert_not_called()
            child.stdout.close.assert_called_once_with()

        def test_explicit_zero_top_count_is_refused(self):
            with patch.dict(globals(), {"TOP": 20}):
                with self.assertRaises(Stop) as caught:
                    s1_runtime(argparse.Namespace(top=0))
            self.assertEqual(caught.exception.code, 13)

        def test_invalid_environment_refused(self):
            with patch.dict(os.environ, {"HOLD_MOUNT": "yes"}):
                with self.assertRaises(Stop) as caught:
                    s1_runtime(argparse.Namespace())
                self.assertEqual(caught.exception.code, 13)

        def test_no_shell_interpolation(self):
            payload = '$(exit 91); space * | "quote"'
            value = run(
                [sys.executable, "-I", "-c", "import sys; print(sys.argv[1])", payload]
            )
            self.assertEqual(value["returncode"], 0)
            self.assertEqual(value["stdout"].strip(), payload)

        def test_invalid_arguments_have_stable_code(self):
            with self.assertRaises(Stop) as caught:
                arguments(["inspect", "--nonexistent-flag"])
            self.assertEqual(caught.exception.code, 13)

        def test_outside_dev_is_not_stat_probed(self):
            with patch.object(
                os, "stat", side_effect=AssertionError("unexpected stat")
            ):
                self.assertIsNone(block_id("/automounted/path"))

        def test_dry_run_does_not_mount_probe_or_create_reports(self):
            ns = {"__name__": "fixture_dry_run", "__file__": str(SCRIPT)}
            exec(compile(SOURCE, str(SCRIPT), "exec"), ns)
            node = {"name": "/dev/fixture", "size": 3000000000000}
            ns["s2_inventory"] = lambda requested: None
            ns["choose_target"] = lambda: node
            ns["require_root"] = lambda: self.fail("dry-run requested privilege")
            ns["run"] = lambda *a, **kw: self.fail("dry-run ran a command")
            ns["initialize_reports"] = lambda: self.fail("dry-run created reports")
            with patch("sys.stdout", new_callable=io.StringIO) as output:
                code_ = ns["inspect"](
                    argparse.Namespace(target="/dev/fixture", dry_run=True)
                )
            self.assertEqual(code_, 0)
            self.assertFalse(json.loads(output.getvalue())["reports_created"])
            self.assertIsNone(ns["OUT"])

        def test_inventory_ambiguous_target_refuses(self):
            with patch.dict(globals(), {"target": "", "candidates": [{}, {}]}):
                with self.assertRaises(Stop) as caught:
                    choose_target()
                self.assertEqual(caught.exception.code, 10)

        def test_report_json_is_strict(self):
            with tempfile.TemporaryDirectory() as tmp:
                with patch.dict(globals(), {"OUT": Path(tmp)}):
                    save(
                        "test.json",
                        {"invalid_filename": "bad-\udcff", "numbers": [1, None]},
                    )
                    result = json.loads(
                        (Path(tmp) / "test.json").read_text(encoding="utf-8")
                    )
                    self.assertEqual(result["invalid_filename"], "bad-\\udcff")

        def test_start_and_final_status_survive_errors(self):
            result = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "not-a-command"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 13)
            self.assertIn("STARTING", result.stderr)
            self.assertIn("ENDING", result.stderr)
            self.assertNotIn("Traceback", result.stderr)

        def test_signal_codes(self):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.assertRaises(Stop) as caught:
                    interrupted(sig, None)
                self.assertEqual(caught.exception.code, 128 + sig)

    class _TestPTY:
        """An owned child session; only its terminal attributes and PID are changed."""

        def __init__(self, argv, env):
            import pty
            import termios

            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                try:
                    attrs = termios.tcgetattr(0)
                    attrs[3] &= ~(termios.ECHO | termios.ECHONL)
                    termios.tcsetattr(0, termios.TCSANOW, attrs)
                    os.execve(str(argv[0]), list(map(str, argv)), env)
                except BaseException as exc:
                    os.write(
                        2, ("PTY child launch failed: " + repr(exc) + "\n").encode()
                    )
                    os._exit(127)
            self.status, self.eof = None, False
            self.output = bytearray()

        def poll(self):
            if self.status is None:
                child, status = os.waitpid(self.pid, os.WNOHANG)
                if child:
                    if os.WIFEXITED(status):
                        self.status = os.WEXITSTATUS(status)
                    elif os.WIFSIGNALED(status):
                        self.status = -os.WTERMSIG(status)
            return self.status

        def collect(self, token=None, timeout=5):
            import select

            start, deadline = len(self.output), time.monotonic() + timeout
            wanted = token.encode() if isinstance(token, str) else token
            while time.monotonic() < deadline:
                self.poll()
                if not self.eof:
                    ready, _, _ = select.select([self.fd], [], [], 0.03)
                    if ready:
                        try:
                            data = os.read(self.fd, 65536)
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            data = b""
                        if data:
                            self.output.extend(data)
                        else:
                            self.eof = True
                if wanted is not None and wanted in self.output[start:]:
                    break
                if self.eof and self.status is not None:
                    break
            return bytes(self.output[start:]).decode("utf-8", "replace")

        def send(self, command):
            data = command.encode("utf-8")
            while data:
                size = os.write(self.fd, data)
                data = data[size:]

        def close(self):
            try:
                if self.poll() is None:
                    try:
                        os.kill(self.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    self.collect(timeout=0.3)
                if self.poll() is None:
                    try:
                        os.kill(self.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    self.collect(timeout=2)
                if self.status is None:
                    _, status = os.waitpid(self.pid, 0)
                    self.status = (
                        os.WEXITSTATUS(status)
                        if os.WIFEXITED(status)
                        else -os.WTERMSIG(status)
                    )
            finally:
                os.close(self.fd)

        def __enter__(self):
            return self

        def __exit__(self, kind, value, traceback):
            self.close()

    class TerminalTests(unittest.TestCase):
        """CLI, source isolation, process lifecycle, and owned-resource cleanup."""

        section = "terminal"

        @classmethod
        def setUpClass(cls):
            cls.canonical = Path(__file__).resolve()
            cls.repo = cls.canonical.parent.parent
            cls.wrappers = (cls.repo / "src/inspect-drive.sh", cls.repo / "bin/tool")
            cls.shells = [(name, shutil.which(name)) for name in ("bash", "dash", "sh")]

        @staticmethod
        def _env():
            env = dict(os.environ)
            env.update(
                PS1="TOOL_TEST_READY> ",
                PS2="TOOL_TEST_MORE> ",
                PROMPT_COMMAND="",
                BASH_ENV="/dev/null",
                ENV="/dev/null",
                HISTFILE="/dev/null",
                HOLD_MOUNT="0",
                DEBUG="0",
                LC_ALL="C.UTF-8",
                PYTHONDONTWRITEBYTECODE="1",
            )
            return env

        def python_cli(self, *args):
            return subprocess.run(
                [sys.executable, "-I", str(self.canonical)] + list(args),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=self._env(),
                timeout=10,
            )

        def shell_exchange(self, name, shell, command):
            argv = (
                [shell, "--noprofile", "--norc", "-i"]
                if name == "bash"
                else [shell, "-i"]
            )
            with _TestPTY(argv, self._env()) as child:
                ready = child.collect("TOOL_TEST_READY> ")
                self.assertIn("TOOL_TEST_READY> ", ready)
                child.send(command + "\n")
                output = child.collect("TOOL_TEST_READY> ")
                self.assertIsNone(child.poll(), output)
                child.send("printf 'SECOND_COMMAND_EXECUTED\\n'\n")
                second = child.collect("SECOND_COMMAND_EXECUTED")
                self.assertIn("SECOND_COMMAND_EXECUTED", second)
                return output

        def test_actual_file_headers_and_shell_syntax(self):
            self.assertEqual(self.canonical.name, "tool.py")
            self.assertTrue(
                self.canonical.read_bytes().startswith(b"#!/usr/bin/env python3\n")
            )
            for wrapper in self.wrappers:
                with self.subTest(wrapper=str(wrapper)):
                    self.assertTrue(wrapper.read_bytes().startswith(b"#!/bin/sh\n"))
                    self.assertTrue(os.access(wrapper, os.X_OK))
                    for name, shell in self.shells:
                        if shell is None:
                            continue
                        result = subprocess.run(
                            [shell, "-n", str(wrapper)],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            timeout=5,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)

        def test_direct_python_help_and_unknown_command(self):
            help_result = self.python_cli("--help")
            self.assertEqual(help_result.returncode, 0, help_result.stderr)
            self.assertIn("usage: " + COMMAND, help_result.stdout)
            error_result = self.python_cli("__tool_unknown_test_command__")
            self.assertEqual(error_result.returncode, 13, error_result.stderr)
            self.assertIn("__tool_unknown_test_command__", error_result.stderr)
            self.assertNotIn("Traceback (most recent call last)", error_result.stderr)

        def test_parent_survives_child_launchers(self):
            commands = ([sys.executable, "-I", str(self.canonical), "--help"],)
            commands += tuple([str(p), "--help"] for p in self.wrappers)
            for name, shell in self.shells:
                if shell is None:
                    continue
                for argv in commands:
                    with self.subTest(shell=name, launcher=argv[0]):
                        command = (
                            "set +e; "
                            + shlex.join(argv)
                            + "; status=$?; printf 'CHILD_STATUS=%s\\nPARENT_SURVIVED\\n' \"$status\""
                        )
                        output = self.shell_exchange(name, shell, command)
                        self.assertIn("CHILD_STATUS=0", output)
                        self.assertIn("PARENT_SURVIVED", output)

        def test_source_refusal_preserves_caller_state(self):
            for name, shell in self.shells:
                if shell is None:
                    continue
                for wrapper in self.wrappers:
                    with self.subTest(shell=name, wrapper=str(wrapper)):
                        command = (
                            "set +e; umask 022; TOOL_TEST_PARENT=original; export TOOL_TEST_PARENT; "
                            "before_flags=$-; before_umask=$(umask); before_traps=$(trap); "
                            "before_path=$PATH; before_locale=$LC_ALL; "
                            "set -- __tool_unknown_test_command__; . "
                            + shlex.quote(str(wrapper))
                            + "; status=$?; "
                            "printf 'SOURCE_STATUS=%s\\n' \"$status\"; "
                            'if [ "$before_flags" = "$-" ] && [ "$before_umask" = "$(umask)" ] && '
                            '[ "$before_traps" = "$(trap)" ] && [ "$before_path" = "$PATH" ] && '
                            '[ "$before_locale" = "$LC_ALL" ] && [ "$TOOL_TEST_PARENT" = original ]; '
                            "then printf 'CALLER_STATE_PRESERVED\\n'; else printf 'CALLER_STATE_CHANGED\\n'; fi; "
                            "printf 'PARENT_SURVIVED\\n'"
                        )
                        output = self.shell_exchange(name, shell, command)
                        self.assertIn("SOURCE_STATUS=13", output)
                        self.assertIn("CALLER_STATE_PRESERVED", output)
                        self.assertIn("PARENT_SURVIVED", output)
                        self.assertNotIn("CALLER_STATE_CHANGED", output)

        def test_primary_terminal_command_has_expected_eof(self):
            argv = [sys.executable, "-I", str(self.canonical), "--help"]
            with _TestPTY(argv, self._env()) as child:
                output = child.collect(timeout=5)
                self.assertEqual(child.poll(), 0, output)
                self.assertTrue(child.eof, output)
                self.assertIn("usage: " + COMMAND, output)

        def test_signal_handlers_are_callable_without_parent_signal_changes(self):
            before = {
                sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)
            }
            for signum in before:
                with self.subTest(signal=signum), self.assertRaises(Stop) as raised:
                    interrupted(signum, None)
                self.assertEqual(raised.exception.code, 128 + signum)
            self.assertEqual(before, {sig: signal.getsignal(sig) for sig in before})

        def test_signal_interrupt_reaps_only_the_owned_command_child(self):
            helper = """
    import importlib.util, os, signal, sys
    spec = importlib.util.spec_from_file_location('tool_signal_fixture', sys.argv[1])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, module.interrupted)
    # Publish the completed PID atomically: existence alone is our readiness signal.
    worker = "from pathlib import Path; import os,sys,time; p=Path(sys.argv[1]); ready=p.with_suffix('.ready'); ready.write_text(str(os.getpid())); os.replace(ready,p); time.sleep(10)"
    try:
        module.run([sys.executable, '-I', '-c', worker, sys.argv[2]], timeout=15)
    except module.Stop as exc:
        print('STOP_CODE=' + str(exc.code), flush=True)
        sys.exit(exc.code)
    sys.exit(99)
    """
            for signum in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(signal=signum), tempfile.TemporaryDirectory(
                    prefix="tool-signal-test-"
                ) as directory:
                    pid_file = Path(directory) / "worker.pid"
                    child = subprocess.Popen(
                        [
                            sys.executable,
                            "-I",
                            "-c",
                            textwrap.dedent(helper),
                            str(self.canonical),
                            str(pid_file),
                        ],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=self._env(),
                    )
                    try:
                        deadline = time.monotonic() + 5
                        while (
                            not pid_file.exists()
                            and child.poll() is None
                            and time.monotonic() < deadline
                        ):
                            time.sleep(0.02)
                        self.assertTrue(
                            pid_file.exists(),
                            "Isolated signal fixture did not start its worker.",
                        )
                        worker_pid = int(pid_file.read_text())
                        child.send_signal(signum)
                        stdout, stderr = child.communicate(timeout=5)
                        self.assertEqual(
                            child.returncode,
                            128 + signum,
                            stderr.decode("utf-8", "replace"),
                        )
                        self.assertIn(
                            ("STOP_CODE=" + str(128 + signum)).encode(), stdout
                        )
                        self.assertFalse(
                            Path("/proc").joinpath(str(worker_pid)).exists(),
                            "run() returned without reaping its worker.",
                        )
                    finally:
                        if child.poll() is None:
                            child.terminate()
                            try:
                                child.communicate(timeout=2)
                            except subprocess.TimeoutExpired:
                                child.kill()
                                child.communicate(timeout=2)
                        else:
                            child.communicate()

    class PersistenceTests(unittest.TestCase):
        def setUp(self):
            self.p = types.ModuleType("tool_persistence_fixture")
            self.p.__file__ = str(SCRIPT)
            exec(compile(SOURCE, str(SCRIPT), "exec"), self.p.__dict__)

            class MockIdentityOS:
                def geteuid(self):
                    return 0

                def __getattr__(self, name):
                    return getattr(os, name)

            self.p.os = MockIdentityOS()

            class Stop(Exception):
                def __init__(self, code, message):
                    self.code, self.message = code, message
                    super().__init__(message)

            self.p.Stop = Stop
            self.temp = tempfile.TemporaryDirectory(prefix="tool-persist-mock-")
            self.root = Path(self.temp.name)
            self.p.PERSIST_FSTAB = self.root / "fstab"
            self.p.PERSIST_ROOT = self.root / "state"
            self.p.PERSIST_MOUNT_ROOT = self.root / "mnt"
            self.p.PERSIST_MOUNT_ROOT.mkdir()
            self.original = b"# original fstab\n"
            self.p.PERSIST_FSTAB.write_bytes(self.original)
            self.report = self.root / "report"
            self.report.mkdir()
            self.node = {
                "name": "/dev/mockpart",
                "maj:min": "8:33",
                "size": 3000000000000,
                "pttype": "gpt",
                "type": "part",
            }
            self.uuid = "11111111-2222-3333-4444-555555555555"
            evidence = {
                "devices.json": {
                    "selected_target": "/dev/mockpart",
                    "blockdevices": [self.node],
                    "probes": [
                        {
                            "device_id": "8:33",
                            "blkid_returncode": 0,
                            "tags": {"UUID": self.uuid, "TYPE": "ext4"},
                        }
                    ],
                },
                "mount_verification.json": {
                    "status": "verified",
                    "loop_read_only": True,
                },
                "status.json": {"collection_completed": True, "exit_code": 0},
            }
            for name, value in evidence.items():
                (self.report / name).write_text(json.dumps(value))
            self.p.flatten = lambda nodes: nodes
            self.p.unescape = lambda text: re.sub(
                r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), text
            )
            self.p.block_id = lambda path: {
                "/dev/mockpart": "8:33",
                "/dev/other": "8:44",
            }.get(str(path))
            self.p.parsed = lambda result, label: (
                json.loads(result["stdout"])
                if not result["returncode"]
                else (_ for _ in ()).throw(Stop(17, label))
            )
            self.actual_trusted = self.p._p_trusted
            self.p._p_trusted = lambda *args, **kwargs: None
            self.actual_live = self.p._p_live
            self.actual_source = self.p._p_source
            self.actual_output_guard = self.p._p_output_guard
            self.p._p_live = lambda *args, **kwargs: self.node.copy()
            self.p._p_source = lambda *args, **kwargs: self.node.copy()
            self.p._p_output_guard = lambda *args, **kwargs: None
            self.rows, self.calls = [], []
            self.p._p_mounts = lambda plan: [dict(r) for r in self.rows]
            self.mount_fail = self.mount_first_then_fail = self.reload_fail_once = False
            self.external_edit = self.tamper_owned = self.unmount_fail = False
            self.p.run = self.fake_run
            self.plan = self.p.persist_plan(self.report, "data")
            self.verification = self.p.persist_verify(self.plan, self.report)

        def tearDown(self):
            self.temp.cleanup()

        def fake_run(self, argv):
            argv = list(map(str, argv))
            self.calls.append(argv)
            result = {"returncode": 0, "stdout": "", "stderr": ""}
            if argv[:2] == ["findmnt", "--fstab"]:
                rows = []
                for line in self.p.PERSIST_FSTAB.read_text().splitlines():
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    fields = line.split()
                    rows.append(
                        {
                            "source": (
                                "/dev/mockpart"
                                if fields[0] == "UUID=" + self.uuid
                                else "/dev/other"
                            ),
                            "target": fields[1],
                        }
                    )
                result["stdout"] = json.dumps({"filesystems": rows})
            elif argv[0] == "systemd-escape":
                result["stdout"] = "mnt-" + STATE_NAMESPACE + "-data.mount\n"
            elif argv[:2] == ["systemctl", "show"]:
                pass
            elif argv == ["systemctl", "daemon-reload"]:
                if self.reload_fail_once:
                    self.reload_fail_once = False
                    result["returncode"] = 1
            elif argv[0] == "mount":
                if not self.mount_fail or self.mount_first_then_fail:
                    self.rows = [
                        {
                            "id": "101",
                            "target": self.plan["target"],
                            "source": "/dev/mockpart",
                            "fstype": "ext4",
                            "vfs_options": ["ro", "nosuid", "nodev", "noexec"],
                            "fs_options": ["ro", "noload"],
                        }
                    ]
                if self.external_edit:
                    with self.p.PERSIST_FSTAB.open("ab") as f:
                        f.write(b"# unrelated administrator edit\n")
                if self.tamper_owned:
                    current = self.p.PERSIST_FSTAB.read_bytes()
                    self.p.PERSIST_FSTAB.write_bytes(
                        current.replace(b"ro,nosuid", b"rw,nosuid")
                    )
                result["returncode"] = int(self.mount_fail)
            elif argv[:2] == ["umount", "--"]:
                result["returncode"] = int(self.unmount_fail)
                if not self.unmount_fail:
                    self.rows = []
            else:
                raise AssertionError("Unexpected real-command boundary: " + repr(argv))
            return result

        def apply(self):
            return self.p.persist_apply(
                self.plan, self.verification, self.plan["sha256"], self.report
            )

        def rollback(self):
            return self.p.persist_rollback(self.plan, self.plan["sha256"], self.report)

        def ledger(self):
            return json.loads(
                (self.p.PERSIST_ROOT / (self.plan["sha256"] + ".json")).read_text()
            )

        def assert_code(self, expected, fn):
            with self.assertRaises(self.p.Stop) as caught:
                fn()
            self.assertEqual(caught.exception.code, expected, str(caught.exception))

        def test_success_and_idempotent_apply(self):
            tx = self.apply()
            self.assertEqual(tx["state"], "applied")
            self.assertEqual(
                self.p.PERSIST_FSTAB.read_bytes(),
                self.original + self.p._p_block(self.plan),
            )
            self.assertTrue(self.apply()["idempotent"])
            self.assertEqual(sum(a[0] == "mount" for a in self.calls), 1)

        def test_rebrand_preserves_existing_plan_block_ledger_and_rollback(self):
            original_plan = dict(self.plan)
            original_block = self.p._p_block(self.plan)
            self.apply()
            self.p.NAME = "Fixture Reach"
            self.p.COMMAND = "fixture-reach"
            self.p.PACKAGE_NAME = "fixture-reach"
            self.p._p_validate(self.plan)
            self.assertEqual(self.p.persist_plan(self.report, "data"), original_plan)
            self.assertEqual(self.p._p_block(self.plan), original_block)
            self.assertTrue(self.apply()["idempotent"])
            self.assertEqual(self.rollback()["state"], "rolled_back")
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)

        def preview(self, action):
            if action == "apply":
                return self.p.persist_apply(
                    self.plan,
                    self.verification,
                    self.plan["sha256"],
                    self.report,
                    dry_run=True,
                )
            return self.p.persist_rollback(
                self.plan, self.plan["sha256"], self.report, dry_run=True
            )

        def test_apply_preview_has_no_state_directory_or_mount(self):
            self.assertEqual(self.preview("apply")["operation"], "apply")
            self.assertFalse(self.p.PERSIST_ROOT.exists())
            self.assertFalse(Path(self.plan["target"]).exists())
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)
            self.assertFalse(any(a[0] in ("mount", "umount") for a in self.calls))

        def test_applied_preview_is_idempotent_without_writes(self):
            self.apply()
            before = self.p.PERSIST_FSTAB.read_bytes()
            ledger = self.ledger()
            self.calls.clear()
            self.p._p_locked = lambda: (_ for _ in ()).throw(
                AssertionError("Preview must not acquire a writing lock")
            )
            self.assertEqual(self.preview("apply")["operation"], "noop")
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger(), ledger)
            self.assertFalse(any(a[0] in ("mount", "umount") for a in self.calls))

        def test_apply_preview_rejects_the_same_stale_verification(self):
            self.p.PERSIST_FSTAB.write_bytes(self.original + b"# newer\n")
            self.assert_code(17, lambda: self.preview("apply"))
            self.assert_code(17, self.apply)
            self.assertFalse(self.p.PERSIST_ROOT.exists())

        def test_inactive_applied_mount_can_be_reviewed_and_remounted(self):
            self.apply()
            self.rows = []
            self.enable_live_transactions()
            before = self.p.PERSIST_FSTAB.read_bytes()
            previous = self.ledger()
            self.assertEqual(self.preview("apply")["operation"], "remount")
            self.assertEqual(self.rows, [])
            self.assertEqual(self.ledger(), previous)
            result = self.apply()
            self.assertTrue(result["remounted"])
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger()["backup_sha256"], previous["backup_sha256"])
            self.assertEqual(sum(a[0] == "mount" for a in self.calls), 2)
            self.assertTrue(self.unused_checks)

        def test_remount_refuses_active_source_before_any_new_mount(self):
            self.apply()
            self.rows = []
            self.enable_live_transactions()
            self.p.assert_unused = lambda node: (_ for _ in ()).throw(
                self.p.Stop(16, "source is active elsewhere")
            )
            self.assert_code(16, lambda: self.preview("apply"))
            self.assert_code(16, self.apply)
            self.assertEqual(sum(a[0] == "mount" for a in self.calls), 1)

        def test_remount_refuses_nonempty_host_directory(self):
            self.apply()
            self.rows = []
            self.enable_live_transactions()
            (Path(self.plan["target"]) / "later-file").touch()
            self.assert_code(17, lambda: self.preview("apply"))
            self.assert_code(17, self.apply)
            self.assertEqual(sum(a[0] == "mount" for a in self.calls), 1)

        def test_remount_refuses_replaced_host_directory(self):
            self.apply()
            self.rows = []
            target = Path(self.plan["target"])
            target.rename(target.with_name("original-target"))
            target.mkdir()
            self.assert_code(17, lambda: self.preview("apply"))
            self.assert_code(17, self.apply)

        def test_failed_remount_preserves_applied_configuration(self):
            self.apply()
            self.rows = []
            before = self.p.PERSIST_FSTAB.read_bytes()
            previous = self.ledger()
            self.mount_fail = self.mount_first_then_fail = True
            self.assert_code(18, self.apply)
            self.assertEqual(self.rows, [])
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger(), previous)
            self.assertTrue(Path(self.plan["target"]).is_dir())

        def test_busy_failed_remount_records_required_recovery(self):
            self.apply()
            self.rows = []
            before = self.p.PERSIST_FSTAB.read_bytes()
            self.mount_fail = self.mount_first_then_fail = self.unmount_fail = True
            self.assert_code(15, self.apply)
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger()["state"], "recovery_required")

        def test_recovered_transaction_is_not_automatically_reset(self):
            self.mount_fail = True
            self.assert_code(18, self.apply)
            self.mount_fail = False
            self.assert_code(17, lambda: self.preview("apply"))
            self.assert_code(17, self.apply)

        def test_hash_confirmation_required(self):
            self.assert_code(
                17,
                lambda: self.p.persist_apply(
                    self.plan, self.verification, "bad", self.report
                ),
            )
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)
            self.assertFalse(self.p.PERSIST_ROOT.exists())

        def test_changed_fstab_requires_new_verify(self):
            self.p.PERSIST_FSTAB.write_bytes(self.original + b"# newer\n")
            self.assert_code(17, self.apply)
            self.assertEqual(
                self.p.PERSIST_FSTAB.read_bytes(), self.original + b"# newer\n"
            )

        def test_duplicate_target_refused(self):
            self.p.PERSIST_FSTAB.write_text(
                "UUID=other " + self.plan["target"] + " ext4 ro 0 0\n"
            )
            self.assert_code(17, lambda: self.p.persist_verify(self.plan, self.report))

        def test_orphan_owned_block_refused(self):
            self.p.PERSIST_FSTAB.write_bytes(self.original + self.p._p_block(self.plan))
            self.verification = self.p.persist_verify(self.plan, self.report)
            self.assert_code(17, self.apply)
            self.assertEqual(
                self.p.PERSIST_FSTAB.read_bytes().count(self.p._p_block(self.plan)), 1
            )

        def test_mount_failure_recovers_exact_backup(self):
            self.original = b"# no trailing newline"
            self.p.PERSIST_FSTAB.write_bytes(self.original)
            self.verification = self.p.persist_verify(self.plan, self.report)
            self.mount_fail = True
            self.assert_code(18, self.apply)
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)
            self.assertFalse(Path(self.plan["target"]).exists())
            self.assertEqual(self.ledger()["state"], "recovered")

        def test_partially_successful_mount_is_unmounted(self):
            self.mount_fail = self.mount_first_then_fail = True
            self.assert_code(18, self.apply)
            self.assertEqual(self.rows, [])
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)

        def test_daemon_reload_failure_recovers(self):
            self.reload_fail_once = True
            self.assert_code(18, self.apply)
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)
            self.assertFalse(any(a[0] == "mount" for a in self.calls))

        def test_recovery_preserves_unrelated_edits(self):
            self.mount_fail = self.external_edit = True
            self.assert_code(18, self.apply)
            self.assertEqual(
                self.p.PERSIST_FSTAB.read_bytes(),
                self.original + b"# unrelated administrator edit\n",
            )

        def test_changed_owned_block_never_overwritten_or_unmounted(self):
            self.mount_fail = self.mount_first_then_fail = self.tamper_owned = True
            self.assert_code(15, self.apply)
            self.assertIn(b"rw,nosuid", self.p.PERSIST_FSTAB.read_bytes())
            self.assertFalse(any(a[0] == "umount" for a in self.calls))
            self.assertEqual(self.ledger()["state"], "recovery_required")

        def test_rollback_then_idempotent_rollback(self):
            self.apply()
            self.assertEqual(self.rollback()["state"], "rolled_back")
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)
            self.assertFalse(Path(self.plan["target"]).exists())
            self.assertTrue(self.rollback()["idempotent"])
            self.assertEqual(self.preview("rollback")["operation"], "noop")

        def test_rollback_preview_checks_ownership_without_mutation(self):
            self.apply()
            before = self.p.PERSIST_FSTAB.read_bytes()
            ledger = self.ledger()
            self.calls.clear()
            self.assertEqual(self.preview("rollback")["operation"], "rollback")
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger(), ledger)
            self.assertTrue(self.rows)
            self.assertFalse(any(a[0] == "umount" for a in self.calls))

        def test_rollback_preview_refuses_changed_owned_block(self):
            self.apply()
            changed = self.p.PERSIST_FSTAB.read_bytes().replace(
                b"ro,nosuid", b"rw,nosuid"
            )
            self.p.PERSIST_FSTAB.write_bytes(changed)
            ledger = self.ledger()
            self.assert_code(15, lambda: self.preview("rollback"))
            self.assertEqual(self.ledger(), ledger)
            self.assert_code(15, self.rollback)
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), changed)
            self.assertFalse(any(a[0] == "umount" for a in self.calls))

        def test_rollback_preview_refuses_replaced_mount(self):
            self.apply()
            self.rows[0]["source"] = "/dev/other"
            ledger = self.ledger()
            self.assert_code(15, lambda: self.preview("rollback"))
            self.assertEqual(self.ledger(), ledger)
            self.assert_code(15, self.rollback)
            self.assertFalse(any(a[0] == "umount" for a in self.calls))

        def test_rollback_preserves_unrelated_edits(self):
            self.apply()
            with self.p.PERSIST_FSTAB.open("ab") as f:
                f.write(b"# preserve me\n")
            self.rollback()
            self.assertEqual(
                self.p.PERSIST_FSTAB.read_bytes(), self.original + b"# preserve me\n"
            )

        def test_rollback_refuses_replacement_source(self):
            self.apply()
            self.rows[0]["source"] = "/dev/other"
            self.assert_code(15, self.rollback)
            self.assertEqual(self.ledger()["state"], "rollback_incomplete")
            self.assertFalse(any(a[0] == "umount" for a in self.calls))

        def test_explicit_rollback_after_remount_uses_reviewed_identity(self):
            self.apply()
            self.rows[0]["id"] = "999"
            self.rollback()
            self.assertEqual(self.rows, [])

        def test_rollback_keeps_nonempty_created_directory(self):
            self.apply()
            self.rows = []
            (Path(self.plan["target"]) / "later-file").write_text("keep")
            self.assert_code(15, self.rollback)
            self.assertTrue((Path(self.plan["target"]) / "later-file").exists())
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)

        def test_rollback_without_present_source(self):
            self.apply()
            self.rows = []
            self.p._p_source = lambda *a, **k: None
            self.rollback()
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)

        def test_existing_empty_target_is_never_removed(self):
            Path(self.plan["target"]).mkdir()
            self.apply()
            self.rollback()
            self.assertTrue(Path(self.plan["target"]).is_dir())

        def test_fstab_file_mode_is_preserved(self):
            self.p.PERSIST_FSTAB.chmod(0o640)
            self.apply()
            self.assertEqual(self.p.PERSIST_FSTAB.stat().st_mode & 0o777, 0o640)

        def test_atomic_replace_detects_stale_expected_bytes(self):
            self.assert_code(
                17, lambda: self.p._p_atomic(self.p.PERSIST_FSTAB, b"stale", b"bad")
            )
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), self.original)

        def test_rw_and_general_home_targets_refused(self):
            for key, value in [("mode", "read-write"), ("target", "/home")]:
                bad = dict(self.plan)
                bad[key] = value
                bad["sha256"] = self.p._p_digest(
                    {k: v for k, v in bad.items() if k != "sha256"}
                )
                self.assert_code(17, lambda: self.p._p_validate(bad))

        def live_fixture(self):
            self.p._p_live = self.actual_live
            self.p._p_source = self.actual_source
            self.live_nodes = [dict(self.node, uuid=self.uuid, fstype="ext4")]
            self.live_probes = {"/dev/mockpart": (0, self.uuid, "ext4")}
            self.live_ids = {
                "/dev/mockpart": "8:33",
                "/dev/disk/by-uuid/" + self.uuid: "8:33",
            }
            self.unused_checks = []
            self.output_checks = []
            self.p.block_id = lambda value: self.live_ids.get(str(value))
            self.p.assert_unused = lambda node: self.unused_checks.append(
                node["maj:min"]
            )
            self.p._p_output_guard = lambda node, paths: self.output_checks.append(
                (node["maj:min"], list(paths))
            )

            def live_run(argv):
                argv = list(map(str, argv))
                self.calls.append(argv)
                if argv[0] == "lsblk":
                    return {
                        "returncode": 0,
                        "stdout": json.dumps({"blockdevices": self.live_nodes}),
                        "stderr": "",
                    }
                if argv[0] == "blkid":
                    rc, uuid, fstype = self.live_probes[argv[-1]]
                    return {
                        "returncode": rc,
                        "stdout": f"UUID={uuid}\nTYPE={fstype}\n" if uuid else "",
                        "stderr": "",
                    }
                raise AssertionError("Unexpected live-check command: " + repr(argv))

            self.p.run = live_run

        def check_live(self):
            return self.p._p_live(self.plan, self.report)

        def enable_live_transactions(self):
            self.live_fixture()
            live_run = self.p.run
            self.p.run = lambda argv: (
                live_run(argv) if argv[0] in ("lsblk", "blkid") else self.fake_run(argv)
            )

        def test_idempotent_apply_accepts_foreign_mounted_root_metadata(self):
            for fstype, uid, mode in [("ntfs", 0, 0o777), ("ext4", 1000, 0o775)]:
                with self.subTest(fstype=fstype, uid=uid, mode=mode):
                    # A separate label/ledger keeps both filesystem scenarios independent.
                    self.p._p_live = lambda *a, **k: self.node.copy()
                    self.p.run = self.fake_run
                    self.p._p_trusted = lambda *a, **k: None
                    device_report = self.report / "devices.json"
                    evidence = json.loads(device_report.read_text())
                    evidence["probes"][0]["tags"]["TYPE"] = fstype
                    device_report.write_text(json.dumps(evidence))
                    self.plan = self.p.persist_plan(self.report, fstype)
                    self.verification = self.p.persist_verify(self.plan, self.report)
                    self.rows = []
                    self.apply()
                    self.enable_live_transactions()
                    self.live_nodes[0]["fstype"] = fstype
                    self.live_probes["/dev/mockpart"] = (0, self.uuid, fstype)
                    target = Path(self.plan["target"])
                    checked_paths = []

                    def trusted(path, allow_missing=False):
                        path = Path(path)
                        checked_paths.append(path)
                        metadata = types.SimpleNamespace(
                            st_uid=uid if path == target else 0,
                            st_mode=stat.S_IFDIR | (mode if path == target else 0o755),
                        )
                        synthetic = types.SimpleNamespace(
                            parents=[], exists=lambda: True, lstat=lambda: metadata
                        )
                        with patch.object(
                            self.p, "_p_path_guard", return_value=synthetic
                        ):
                            self.actual_trusted(path, allow_missing)

                    self.p._p_trusted = trusted
                    with patch.object(shutil, "which", return_value="/usr/bin/ntfs-3g"):
                        self.assertEqual(self.preview("apply")["operation"], "noop")
                        self.assertTrue(self.apply()["idempotent"])
                    self.assertNotIn(target, checked_paths)
                    self.assertIn(target.parent, checked_paths)
                    self.assertEqual(self.unused_checks, [])
                    # Keep the next scenario free of this plan's fstab/UUID entry.
                    self.p.PERSIST_FSTAB.write_bytes(self.original)

        def test_owned_mount_still_requires_trusted_host_parent(self):
            self.apply()
            self.enable_live_transactions()
            parent = Path(self.plan["target"]).parent

            def untrusted_parent(path, *args):
                if Path(path) == parent:
                    raise self.p.Stop(17, "Host mountpoint ancestor is writable")

            self.p._p_trusted = untrusted_parent
            self.assert_code(17, lambda: self.preview("apply"))
            self.assert_code(17, self.apply)

        def test_owned_mount_rejects_wrong_source_and_weakened_flags(self):
            self.apply()
            self.enable_live_transactions()
            valid = dict(self.rows[0])
            for field, value in [
                ("source", "/dev/other"),
                ("vfs_options", ["ro", "nosuid", "nodev"]),
                ("fs_options", ["rw"]),
            ]:
                with self.subTest(field=field):
                    self.rows = [dict(valid, **{field: value})]
                    self.assert_code(17, lambda: self.preview("apply"))
                    self.assert_code(17, self.apply)

        def test_actual_live_unique_identity_checks_output_then_unused(self):
            self.live_fixture()
            found = self.check_live()
            self.assertEqual(found["maj:min"], "8:33")
            self.assertEqual(self.unused_checks, ["8:33"])
            self.assertEqual(len(self.output_checks), 1)

        def test_actual_live_duplicate_uuid_refused(self):
            self.live_fixture()
            self.live_nodes.append(
                dict(self.live_nodes[0], name="/dev/clone", **{"maj:min": "8:49"})
            )
            self.live_probes["/dev/clone"] = (0, self.uuid, "ext4")
            self.assert_code(17, self.check_live)
            self.assertEqual(self.unused_checks, [])

        def test_actual_live_missing_uuid_refused(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (2, "", "")
            self.assert_code(17, self.check_live)

        def test_actual_live_uuid_link_mismatch_refused(self):
            self.live_fixture()
            self.live_ids["/dev/disk/by-uuid/" + self.uuid] = "8:99"
            self.assert_code(17, self.check_live)

        def test_actual_live_missing_uuid_link_refused(self):
            self.live_fixture()
            del self.live_ids["/dev/disk/by-uuid/" + self.uuid]
            self.assert_code(17, self.check_live)

        def test_actual_live_size_type_pttype_drift_refused(self):
            for field, value in [
                ("size", 3000000000001),
                ("type", "lvm"),
                ("pttype", "dos"),
            ]:
                with self.subTest(field=field):
                    self.live_fixture()
                    self.live_nodes[0][field] = value
                    self.assert_code(17, self.check_live)

        def test_actual_live_filesystem_type_drift_refused(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (0, self.uuid, "xfs")
            self.assert_code(17, self.check_live)

        def test_actual_live_evidence_hash_change_refused_before_probe(self):
            self.live_fixture()
            self.calls = []
            status = self.report / "status.json"
            payload = json.loads(status.read_text())
            payload["changed"] = True
            status.write_text(json.dumps(payload))
            self.assert_code(17, self.check_live)
            self.assertEqual(self.calls, [])

        def test_actual_live_ambiguous_signature_refused(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (8, self.uuid, "ext4")
            self.assert_code(17, self.check_live)

        def test_actual_live_unreadable_unrelated_signature_refused(self):
            self.live_fixture()
            self.live_nodes.append(
                dict(self.live_nodes[0], name="/dev/unreadable", **{"maj:min": "8:49"})
            )
            self.live_probes["/dev/unreadable"] = (124, "", "")
            self.assert_code(17, self.check_live)

        def test_actual_live_unformatted_unrelated_device_is_allowed(self):
            self.live_fixture()
            self.live_nodes.append(
                dict(self.live_nodes[0], name="/dev/empty", **{"maj:min": "8:49"})
            )
            self.live_probes["/dev/empty"] = (2, "", "")
            self.assertEqual(self.check_live()["maj:min"], "8:33")

        def test_actual_live_existing_target_mount_refused(self):
            self.live_fixture()
            self.rows = [{"id": "77", "target": self.plan["target"]}]
            self.assert_code(17, self.check_live)

        def test_actual_live_nonempty_target_refused(self):
            self.live_fixture()
            target = Path(self.plan["target"])
            target.mkdir()
            (target / "keep").touch()
            self.assert_code(17, self.check_live)

        def test_actual_live_host_use_guard_is_not_bypassed(self):
            self.live_fixture()
            self.p.assert_unused = lambda node: (_ for _ in ()).throw(
                self.p.Stop(16, "synthetic active holder")
            )
            self.assert_code(16, self.check_live)

        def test_actual_live_inspection_source_lvm_plan_refused(self):
            self.live_fixture()
            bad = dict(self.plan)
            bad["source"] = dict(bad["source"], node_type="lvm")
            bad["sha256"] = self.p._p_digest(
                {k: v for k, v in bad.items() if k != "sha256"}
            )
            self.assert_code(17, lambda: self.p._p_live(bad, self.report))

        def guard_fixture(self, fs_source, identity):
            sysbase = self.root / "fake-sys" / "dev" / "block"
            sysbase.mkdir(parents=True)
            real_path = Path
            self.p.Path = lambda value: (
                sysbase if str(value) == "/sys/dev/block" else real_path(value)
            )
            self.p.block_id = lambda path: identity if str(path) == fs_source else None

            def guard_run(argv):
                self.assertEqual(argv[0], "findmnt")
                return {
                    "returncode": 0,
                    "stdout": json.dumps(
                        {
                            "filesystems": [
                                {
                                    "source": fs_source,
                                    "fstype": "ext4",
                                    "maj:min": identity,
                                }
                            ]
                        }
                    ),
                    "stderr": "",
                }

            self.p.run = guard_run
            return sysbase

        def test_output_guard_rejects_direct_source_overlap(self):
            self.guard_fixture("/dev/mockpart", "8:33")
            self.assert_code(
                17, lambda: self.actual_output_guard(self.node, [self.report])
            )

        def test_output_guard_rejects_device_mapper_dependency_overlap(self):
            sysbase = self.guard_fixture("/dev/mock-dm", "253:0")
            slave = sysbase / "253:0" / "slaves" / "mock-source"
            slave.mkdir(parents=True)
            (slave / "dev").write_text("8:33\n")
            self.assert_code(
                17, lambda: self.actual_output_guard(self.node, [self.report])
            )

        def test_output_guard_rejects_loop_backing_dependency_overlap(self):
            sysbase = self.guard_fixture("/dev/mock-loop", "7:77")
            backing = sysbase / "7:77" / "loop" / "backing_file"
            backing.parent.mkdir(parents=True)
            backing.write_text("/dev/mock-underlying\n")
            self.p.os.stat = lambda path: (
                types.SimpleNamespace(
                    st_mode=0o60600, st_rdev=os.makedev(8, 33), st_dev=0
                )
                if str(path) == "/dev/mock-underlying"
                else os.stat(path)
            )
            self.assert_code(
                17, lambda: self.actual_output_guard(self.node, [self.report])
            )

        def test_output_guard_allows_unrelated_storage(self):
            sysbase = self.guard_fixture("/dev/mock-dm", "253:0")
            slave = sysbase / "253:0" / "slaves" / "other"
            slave.mkdir(parents=True)
            (slave / "dev").write_text("8:1\n")
            self.actual_output_guard(self.node, [self.report])

        def test_empty_fstab_findmnt_code_one_is_supported(self):
            original_run = self.p.run

            def empty_run(argv):
                if list(argv)[:2] == ["findmnt", "--fstab"]:
                    return {"returncode": 1, "stdout": "", "stderr": ""}
                return original_run(argv)

            self.p.run = empty_run
            self.p._p_conflicts(self.plan, self.node, self.p.PERSIST_FSTAB.read_bytes())

        def test_rollback_output_overlap_refused_before_lock_or_write(self):
            self.apply()
            before = self.p.PERSIST_FSTAB.read_bytes()
            ledger = self.ledger()
            self.p._p_output_guard = lambda node, paths: (_ for _ in ()).throw(
                self.p.Stop(17, "synthetic report/state/fstab overlap")
            )
            self.p._p_locked = lambda: (_ for _ in ()).throw(
                AssertionError("Lock must not be created before output guard")
            )
            self.assert_code(17, self.rollback)
            self.assertEqual(self.p.PERSIST_FSTAB.read_bytes(), before)
            self.assertEqual(self.ledger(), ledger)

        def test_rollback_missing_source_with_existing_mount_refused_before_lock(self):
            self.apply()
            self.p._p_source = lambda *a, **k: None
            self.p._p_locked = lambda: (_ for _ in ()).throw(
                AssertionError("No lock for ambiguous remaining mount")
            )
            self.assert_code(17, self.rollback)

        def test_rollback_reverifies_storage_under_lock(self):
            self.apply()
            self.rows = []
            checks = []
            self.p._p_output_guard = lambda node, paths: checks.append(list(paths))
            self.rollback()
            self.assertEqual(len(checks), 2)
            self.assertEqual(
                checks[0], [self.p.PERSIST_FSTAB, self.p.PERSIST_ROOT, self.report]
            )

        def test_actual_source_positive_absence_permitted_for_inactive_rollback(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (2, "", "")
            del self.live_ids["/dev/disk/by-uuid/" + self.uuid]
            self.assertIsNone(self.p._p_source(self.plan, allow_absent=True))

        def test_code_two_with_read_error_is_not_absence(self):
            self.live_fixture()
            original_run = self.p.run

            def failing_probe(argv):
                if argv[0] == "blkid":
                    return {
                        "returncode": 2,
                        "stdout": "",
                        "stderr": "cannot read device",
                    }
                return original_run(argv)

            self.p.run = failing_probe
            self.assert_code(17, lambda: self.p._p_source(self.plan, allow_absent=True))

        def test_unreadable_signature_with_existing_uuid_link_is_not_absence(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (2, "", "")
            self.assert_code(17, lambda: self.p._p_source(self.plan, allow_absent=True))

        def test_initial_backup_and_state_directory_entries_are_synced(self):
            synced = []
            self.p._p_sync_directory = lambda directory: synced.append(Path(directory))
            self.apply()
            self.assertIn(self.p.PERSIST_ROOT.parent, synced)
            self.assertIn(self.p.PERSIST_ROOT, synced)

        def test_automount_path_is_refused_before_its_lookup(self):
            row = {"fstype": "autofs", "target": str(self.root / "automatic")}
            self.p.proc_mounts = lambda value: [row]
            original_lstat = Path.lstat
            seen = []

            def tracked_lstat(path, *args, **kwargs):
                seen.append(str(path))
                return original_lstat(path, *args, **kwargs)

            with patch.object(Path, "lstat", tracked_lstat):
                self.assert_code(
                    17, lambda: self.p._p_read(self.root / "automatic" / "data")
                )
            self.assertNotIn(str(self.root / "automatic"), seen)

        def test_symlink_report_is_refused(self):
            link = self.root / "alias"
            link.symlink_to(self.report, target_is_directory=True)
            self.assert_code(17, lambda: self.p._p_read(link / "status.json"))

        def test_actual_source_ambiguity_never_counts_as_absence(self):
            self.live_fixture()
            self.live_probes["/dev/mockpart"] = (8, "", "")
            self.assert_code(17, lambda: self.p._p_source(self.plan, allow_absent=True))

    loader = unittest.TestLoader()
    selected_suite = unittest.TestSuite()
    sections = {
        "S1": [ProjectConfigTests, RuntimeTests],
        "S2": [RuntimeTests],
        "S3": [CleanupTests],
        "S4": [InspectorTests],
        "S5": [InspectorTests],
        "S6": [InspectorTests],
        "S7": [PersistenceTests],
        "terminal": [TerminalTests],
        "all": [
            ProjectConfigTests,
            RuntimeTests,
            InspectorTests,
            CleanupTests,
            PersistenceTests,
            TerminalTests,
        ],
    }
    for test_class in sections[args.section]:
        selected_suite.addTests(loader.loadTestsFromTestCase(test_class))
    began = time.monotonic()
    result = unittest.TextTestRunner(
        stream=sys.stderr, verbosity=2 if args.verbose else 1
    ).run(selected_suite)
    summary = {
        "schema_version": 1,
        "version": VERSION,
        "section": args.section,
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "successful": result.wasSuccessful(),
        "elapsed_seconds": round(time.monotonic() - began, 6),
        "real_block_device_operations": False,
        "ordinary_fixture_files_written": True,
        "real_mount_integration_tested": False,
        "test_location": "in-file",
        "runtime": sys.version.split()[0],
    }
    print(
        json.dumps(summary, indent=2)
        if args.json
        else f"Self-test: {summary['tests']} tests; {summary['failures']} failures; {summary['errors']} errors; "
        f"{summary['skipped']} skipped. No real mounts were exercised."
    )
    return 0 if result.wasSuccessful() else 19


def persistence_command(args):
    """Consume reviewed files; original inspection reports remain unchanged."""
    require_root()
    if args.command == "plan":
        log(
            "WHAT IT'S DOING",
            "Build a read-only plan from completed inspection evidence.",
        )
        plan = persist_plan(args.report, args.label)
        result = dict(plan, preview_fstab=_p_block(plan).decode("utf-8"))
        # Preview is printed to stderr; the plan JSON must match its exact schema.
        log(
            "ABOUT TO DO",
            "Review this entry before verify/apply: "
            + _p_block(plan).decode().splitlines()[1],
        )
        result = plan
    else:
        try:
            plan = json.loads(_p_read(args.plan)[0])
            _p_validate(plan)
        except (ValueError, TypeError, OSError, KeyError) as exc:
            raise Stop(17, "Cannot load a valid plan: " + str(exc))
        if args.command == "verify":
            log(
                "WHAT IT'S DOING",
                "Reprobe UUID uniqueness, identity, usage, mountpoint and configuration conflicts.",
            )
            result = persist_verify(plan, args.report)
        else:
            if args.confirm != plan["sha256"]:
                raise Stop(
                    17, "Confirmation must be the exact SHA-256 from the reviewed plan."
                )
            verification = None
            if args.command == "apply":
                try:
                    verification = json.loads(_p_read(args.verification)[0])
                except (ValueError, OSError) as exc:
                    raise Stop(
                        17, "Cannot read the separate verification record: " + str(exc)
                    )
                if verification.get("plan_sha256") != plan["sha256"]:
                    raise Stop(17, "Verification record belongs to a different plan.")
            if args.dry_run:
                log(
                    "WHAT IT'S DOING",
                    "Validate only; leave mount and persistence configuration unchanged.",
                )
                result = (
                    persist_apply(
                        plan, verification, args.confirm, args.report, dry_run=True
                    )
                    if args.command == "apply"
                    else persist_rollback(plan, args.confirm, args.report, dry_run=True)
                )
            else:
                log(
                    "ABOUT TO DO",
                    "Apply the explicit "
                    + args.command
                    + " transaction for "
                    + plan["target"]
                    + "; no reboot.",
                )
                transaction = (
                    persist_apply(plan, verification, args.confirm, args.report)
                    if args.command == "apply"
                    else persist_rollback(plan, args.confirm, args.report)
                )
                # /etc/fstab can contain credentials. Its backup stays in the
                # private ledger; never copy those bytes into shareable stdout.
                result = {
                    key: transaction[key]
                    for key in (
                        "schema_version",
                        "state",
                        "source_id",
                        "mount_id",
                        "created_target",
                        "idempotent",
                        "remounted",
                    )
                    if key in transaction
                }
                result.update(
                    plan_sha256=plan["sha256"],
                    target=plan["target"],
                    mode="read-only",
                    transaction_file=str(PERSIST_ROOT / (plan["sha256"] + ".json")),
                )
    print(json.dumps(clean(result), indent=2), flush=True)
    log("JUST DID", args.command + " completed; inspection evidence was not edited.")
    return 0


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(13, message)


def arguments(argv):
    parser = ArgumentParser(
        prog=COMMAND,
        description="Inspect disks safely; keep reviewed read-only mounts across reboots.",
    )
    parser.add_argument("--version", action="version", version=COMMAND + " " + VERSION)
    parser.add_argument(
        "--print-launcher",
        action="store_true",
        help="Print the absolute direct launcher path for a reviewed sudo command.",
    )
    commands = parser.add_subparsers(dest="command")
    for name, help_text in [
        ("inventory", "List disks; do not mount or create reports."),
        ("inspect", "Acquire read-only Windows and saved-content evidence."),
        ("plan", "Generate a reviewed persistent read-only mount plan."),
        ("verify", "Recheck a saved plan against current hardware."),
        ("apply", "Apply a confirmed, reverified persistent mount plan."),
        ("rollback", "Remove only the exact persistent block owned by a plan."),
        (
            "self-test",
            "Run in-file tests using ordinary fixtures and pseudo-terminals.",
        ),
    ]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument(
            "--verbose",
            action="store_true",
            help="Log command arguments and detailed failures.",
        )
        if name in ("inventory", "inspect"):
            command.add_argument(
                "--target",
                default=os.environ.get("TARGET", ""),
                help="Explicit block device or /dev/disk/by-uuid link.",
            )
            command.add_argument(
                "--json",
                action="store_true",
                help="Print strict inventory JSON (inspect reports are always JSON).",
            )
            command.add_argument(
                "--dry-run",
                action="store_true",
                help="Inventory and describe actions; do not probe, mount or write reports.",
            )
        if name == "inspect":
            command.add_argument(
                "--top",
                type=int,
                help="Largest files per profile, 1..200 (TOP_N, default 20).",
            )
            command.add_argument(
                "--hash-count",
                type=int,
                help="Whole-file hashes, 0..50 (HASH_COUNT, default 50).",
            )
            command.add_argument(
                "--hold-mount",
                action="store_true",
                help="Retain only a completed, verified read-only acquisition mount.",
            )
        if name == "plan":
            command.add_argument("--report", required=True, type=Path)
            command.add_argument(
                "--label",
                required=True,
                help="Safe name for /mnt/" + STATE_NAMESPACE + "-LABEL.",
            )
        if name in ("verify", "apply", "rollback"):
            command.add_argument("--report", required=True, type=Path)
            command.add_argument("--plan", required=True, type=Path)
        if name == "apply":
            command.add_argument("--verification", required=True, type=Path)
        if name in ("apply", "rollback"):
            command.add_argument(
                "--confirm",
                required=True,
                help="Exact SHA-256 printed by plan; binds approval to these options.",
            )
            command.add_argument("--dry-run", action="store_true")
        if name == "self-test":
            command.add_argument(
                "--json",
                action="store_true",
                help="Print the test summary as strict JSON.",
            )
            command.add_argument(
                "--section",
                choices=["all", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "terminal"],
                default="all",
            )
    if not argv:
        argv = ["inventory"]
    return parser.parse_args(argv)


def s7_dispatch(args):
    if args.print_launcher:
        if args.command is not None:
            raise Stop(13, "Use --print-launcher without a subcommand.")
        launcher = PROJECT_ROOT / "bin/tool"
        if not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise Stop(
                12, "The installed package is missing its executable bin/tool launcher."
            )
        print(str(launcher), flush=True)
        return 0
    if args.command == "inventory":
        s2_inventory(args.target)
        print(
            json.dumps(clean(devices), indent=2) if args.json else inventory_table(),
            end="\n" if args.json else "",
        )
        log(
            "JUST DID",
            "Listed "
            + str(len(flat))
            + " block-device records; no mount or report directory created.",
        )
        return 0
    if args.command == "inspect":
        return inspect(args)
    if args.command == "self-test":
        return self_test(args)
    if args.command in ("plan", "verify", "apply", "rollback"):
        return persistence_command(args)
    raise Stop(13, "Choose a subcommand; use " + COMMAND + " --help.")


def main(argv=None):
    started = time.monotonic()
    code = 0
    old_handlers = {}
    log("STARTING", COMMAND + " " + VERSION)
    try:
        args = arguments(sys.argv[1:] if argv is None else argv)
        if sys.version_info < PYTHON_MINIMUM:
            raise Stop(
                12, "CPython " + PROJECT["python_minimum"] + " or newer is required."
            )
        if not sys.platform.startswith("linux"):
            raise Stop(13, "Linux is required. Use --help on other platforms.")
        s1_runtime(args)
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            old_handlers[sig] = signal.signal(sig, interrupted)
        log(
            "WHAT IT'S DOING",
            "locate installed launcher" if args.print_launcher else args.command,
        )
        code = s7_dispatch(args)
        sys.stdout.flush()
    except Stop as exc:
        code = exc.code
        log("REFUSED", exc.message, "ERROR")
    except SystemExit as exc:
        code = int(exc.code or 0)
    except BrokenPipeError:
        code = 141
        # A reader such as head closed stdout; do not produce a shutdown traceback.
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except Exception as exc:
        code = 14
        log("ERROR", type(exc).__name__ + ": " + str(exc), "ERROR")
        if DEBUG:
            traceback.print_exc()
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
        retained = bool(mountinfo.get("retained"))
        log(
            "ENDING",
            f"exit={code}; elapsed_seconds={time.monotonic() - started:.3f}; "
            f"inspection_mount_retained={str(retained).lower()}"
            + ("; reports=" + str(OUT) if OUT else ""),
            "INFO" if code == 0 else "ERROR",
        )
    return code


if __name__ == "__main__":
    sys.exit(main())

# DORMANT TEMPLATES — examples only; expert review and current verification first.
# UUID=<NTFS_UUID> /mnt/disker-windows ntfs-3g ro,norecover,nosuid,nodev,noexec,nofail 0 0
# UUID=<LINUX_UUID> /mnt/disker-data ext4 ro,noload,nosuid,nodev,noexec,nofail 0 0
# /etc/systemd/system/mnt-disker\x2dwindows.mount
# [Unit]
# Description=Reviewed read-only Windows data
# [Mount]
# What=/dev/disk/by-uuid/<NTFS_UUID>
# Where=/mnt/disker-windows
# Type=ntfs-3g
# Options=ro,norecover,nosuid,nodev,noexec
# [Install]
# WantedBy=multi-user.target
# mergerfs -o ro,nosuid,nodev,noexec,category.create=mfs,minfreespace=50G /srv/home-a:/srv/home-b /srv/home-pool
# Add explicit branch dependencies before any reviewed future writable pool.
