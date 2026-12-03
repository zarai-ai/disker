#!/usr/bin/env bash
set -euo pipefail
umask 077
export LC_ALL=C.UTF-8 PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export HOLD_MOUNT="${HOLD_MOUNT:-0}" DEBUG="${DEBUG:-0}"
export TARGET="${TARGET:-}" TOP_N="${TOP_N:-20}" HASH_COUNT="${HASH_COUNT:-50}"
if (( EUID != 0 )); then printf 'ERROR=Run with sudo bash inspect-drive.sh\n' >&2; exit 13; fi
if ! command -v python3 >/dev/null; then printf 'ERROR=python3 unavailable\n' >&2; exit 12; fi
case "$HOLD_MOUNT:$DEBUG" in 0:0|0:1|1:0|1:1) ;; *) exit 13 ;; esac
exec python3 - <<'PY'
import base64, csv, datetime as dt, errno, hashlib, heapq, json, os, re
import shlex, shutil, signal, stat, struct, subprocess, sys, tempfile, time, traceback
from pathlib import Path

OUT = RAW = MNT = None
HOLD = os.environ['HOLD_MOUNT'] == '1'
DEBUG = os.environ['DEBUG'] == '1'
SCHEMA = 1
FIELDS = ('ProductName CurrentBuild CurrentBuildNumber CurrentVersion DisplayVersion '
          'ReleaseId EditionID InstallationType UBR BuildLabEx '
          'CurrentMajorVersionNumber CurrentMinorVersionNumber').split()
STANDARD = ['Downloads', 'Desktop', 'Documents', 'Pictures', 'Videos', 'Music']
state = {'schema_version': SCHEMA, 'stage': 'initializing', 'exit_code': None,
         'started_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'issues': []}
devices, windows = {}, {'status': 'not_examined'}
users = {'status': 'not_examined', 'profiles': [], 'other_data': []}
mountinfo = {'status': 'not_attempted', 'mountpoint': str(MNT), 'retained': False}
top, selected, loop, verified, completed = [], None, None, False, False
mount_id, target_dev, target_fs = None, None, None
lookups = {}
csv_fields = ['scope', 'path', 'path_bytes_base64', 'size_bytes', 'allocated_bytes',
              'mtime_ns', 'sha256', 'hash_status', 'bytes_hashed']

def clean(value):
    if isinstance(value, str): return value.encode('utf-8', 'backslashreplace').decode('utf-8')
    if isinstance(value, dict): return {clean(str(k)): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [clean(v) for v in value]
    return value

def save(name, value):
    pending = OUT / (name + '.tmp')
    with pending.open('w', encoding='utf-8') as f:
        json.dump(clean(value), f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write('\n')
    pending.replace(OUT / name)

def text(name, value):
    (OUT / name).write_text(clean(value), encoding='utf-8')

def issue(message, code=0):
    state['issues'].append({'code': code, 'message': clean(message)})

class Stop(Exception):
    def __init__(self, code, message): self.code, self.message = code, message

def run(argv, log=None, stdin=None, timeout=45):
    argv = list(map(str, argv))
    if DEBUG: print(shlex.join(argv), file=sys.stderr)
    try:
        p = subprocess.run(argv, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, check=False)
        r = {'argv': argv, 'returncode': p.returncode,
             'stdout': p.stdout.decode('utf-8', 'replace'), 'stderr': p.stderr.decode('utf-8', 'replace')}
    except subprocess.TimeoutExpired as e:
        r = {'argv': argv, 'returncode': 124, 'stdout': (e.stdout or b'').decode('utf-8', 'replace'),
             'stderr': 'TIMEOUT\n' + (e.stderr or b'').decode('utf-8', 'replace')}
    except OSError as e:
        r = {'argv': argv, 'returncode': 127, 'stdout': '', 'stderr': str(e)}
    if log:
        try:
            with (OUT / log).open('a', encoding='utf-8') as f:
                f.write('$ ' + shlex.join(argv) + '\n' + r['stdout'] + r['stderr'] +
                        '\nRETURN_CODE=' + str(r['returncode']) + '\n')
        except OSError as e: issue('Cannot write command log: ' + str(e), 14)
    return r

def parsed(r, description):
    if r['returncode']: raise Stop(12, description + ': ' + r['stderr'].strip())
    try: return json.loads(r['stdout'])
    except ValueError: raise Stop(12, description + ': invalid JSON')

def flush():
    for name, data in [('devices.json', devices), ('windows_evidence.json', windows),
                       ('users_summary.json', users), ('mount_verification.json', mountinfo),
                       ('status.json', state)]: save(name, data)
    with (OUT / 'top_files.csv.tmp').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=csv_fields, extrasaction='ignore')
        w.writeheader()
        for row in top: w.writerow(clean(row))
    (OUT / 'top_files.csv.tmp').replace(OUT / 'top_files.csv')

def flatten(nodes):
    for node in nodes:
        yield node
        yield from flatten(node.get('children', []))

def block_id(path):
    if not str(path).startswith('/dev/'): return None
    try:
        s = os.stat(path)
        if stat.S_ISBLK(s.st_mode): return f'{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}'
    except OSError: pass
    return None

def unescape(s): return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), s)

def proc_mounts(data):
    rows = []
    for line in data.splitlines():
        left, right = line.split(' - ', 1)
        a, b = left.split(), right.split()
        rows.append({'id': a[0], 'device_id': a[2], 'target': unescape(a[4]),
                     'vfs_options': a[5].split(','), 'fstype': b[0],
                     'source': unescape(b[1]), 'fs_options': b[2].split(',')})
    return rows

def assert_unused(node):
    identity = node['maj:min']
    syspath = Path('/sys/dev/block') / identity
    related = {identity}
    resolved = syspath.resolve()
    if (resolved / 'partition').exists(): related.add((resolved.parent / 'dev').read_text().strip())
    if any(list((Path('/sys/dev/block') / i / 'holders').iterdir()) for i in related):
        raise Stop(16, 'Target or whole parent disk has active device-mapper/RAID holders.')
    seen, conflicts, inaccessible = set(), [], []
    for p in Path('/proc').iterdir():
        if not p.name.isdigit(): continue
        try:
            ns = (p / 'ns/mnt').stat().st_ino
            if ns in seen: continue
            data = (p / 'mountinfo').read_text()
            seen.add(ns)
            for row in proc_mounts(data):
                if row['device_id'] in related or block_id(row['source']) in related:
                    conflicts.append(dict(row, namespace_inode=ns, pid=p.name))
        except (FileNotFoundError, ProcessLookupError): continue
        except PermissionError: inaccessible.append(p.name)
    loops = parsed(run(['losetup', '--list', '--json', '--output', 'NAME,BACK-FILE,RO'],
                       'raw/loop-before.log'), 'loop inventory').get('loopdevices', [])
    aliases = [x for x in loops if block_id(x.get('back-file', '')) in related]
    swaps = [unescape(x.split()[0]) for x in Path('/proc/swaps').read_text().splitlines()[1:]]
    active_swap = [x for x in swaps if block_id(x) in related]
    devices['use_checks'] = {'visible_mount_namespaces': len(seen), 'existing_mounts': conflicts,
                            'inaccessible_pids': inaccessible, 'loop_aliases': aliases, 'swap': active_swap}
    flush()
    if conflicts or aliases or active_swap or inaccessible:
        raise Stop(16, 'Exclusive inspection unavailable: existing mount, loop, swap, or inaccessible namespace; see devices.json.')

def counters(node):
    try:
        a = [int(x) for x in (Path('/sys/dev/block') / node['maj:min'] / 'stat').read_text().split()]
        return {'writes_completed': a[4], 'sectors_written': a[6]}
    except (OSError, ValueError, IndexError): return None

def owns_loop():
    if not loop or not selected or block_id(loop) is None: return False
    p = Path('/sys/dev/block') / block_id(loop) / 'loop/backing_file'
    try: return block_id(unescape(p.read_text().strip())) == selected['maj:min']
    except OSError: return False

def resolve_ci(parts):
    if parts in lookups: return lookups[parts][0]
    path = MNT
    status, detail = 'present', None
    for part in parts.split('/'):
        try:
            matches = [x for x in path.iterdir() if x.name.casefold() == part.casefold()]
            if not matches: status = 'absent'; break
            if len(matches) != 1: status = 'ambiguous'; break
            path = matches[0]
            s = path.lstat()
            if stat.S_ISLNK(s.st_mode): status = 'skipped_link'; break
            if s.st_dev != target_dev: status = 'skipped_other_device'; break
        except OSError as e: status, detail = 'unreadable', str(e); break
    if status not in ('present', 'absent'): issue('Path lookup ' + status + ': ' + parts, 14)
    lookups[parts] = (path if status == 'present' else None, {'status': status, 'error': detail})
    return lookups[parts][0]

def registry_values(output):
    q = r'((?:[^"\\]|\\.)*)'
    pattern = re.compile(r'^"' + q + r'"=(?:"' + q + r'"|str\(\d+\):"' + q +
                         r'"|dword:([0-9a-fA-F]+))[ \t]*$', re.MULTILINE)
    values = dict.fromkeys(FIELDS)
    for m in pattern.finditer(output):
        key, plain, expanded, number = m.groups()
        if key in values:
            values[key] = int(number, 16) if number is not None else re.sub(r'\\(["\\])', r'\1', plain if plain is not None else expanded)
    return values

def examine_windows():
    evidence = {}
    for name in ['Windows', 'Windows/System32/config/SOFTWARE', 'Windows/System32/winload.efi',
                 'Windows/System32/winload.exe', 'Boot/BCD', 'EFI/Microsoft/Boot/BCD', 'bootmgr', 'hiberfil.sys']:
        p = resolve_ci(name)
        try: s = p.lstat() if p else None
        except OSError as e:
            s = None
            lookups[name] = (None, {'status':'unreadable', 'error':str(e)})
            issue('Cannot stat Windows evidence: ' + name, 14)
        valid = bool(s and (stat.S_ISDIR(s.st_mode) if name == 'Windows' else stat.S_ISREG(s.st_mode)))
        lookup = lookups[name][1]
        evidence[name] = {'present': valid if lookup['status'] in ('present','absent') else None, **lookup,
                          'path': str(p.relative_to(MNT)) if valid else None,
                          'size_bytes': s.st_size if valid and stat.S_ISREG(s.st_mode) else None}
    windows.update(status='examined', paths=evidence, registry_values=dict.fromkeys(FIELDS),
                   version_verified=False, bootability='not_tested', method='none',
                   note='BCD may be on a separate EFI/system partition; absence here is not absence of Windows. A hiberfil.sys file alone does not prove active hibernation.')
    hive = resolve_ci('Windows/System32/config/SOFTWARE')
    header_ok = False
    if hive and evidence['Windows/System32/config/SOFTWARE']['present']:
        header = b''
        try:
            fd = os.open(hive, os.O_RDONLY | os.O_NOFOLLOW)
            try: header = os.read(fd, 32)
            finally: os.close(fd)
        except OSError as e:
            windows['hive_read_error'] = str(e)
            issue('SOFTWARE hive header could not be read: ' + str(e), 14)
        header_ok = len(header) == 32 and header[:4] == b'regf'
        windows['hive_header_valid'] = header_ok
        if header_ok:
            seq1, seq2 = struct.unpack_from('<II', header, 4)
            windows['hive_sequences'] = {'primary': seq1, 'secondary': seq2, 'dirty_or_incomplete': seq1 != seq2}
        if header_ok and shutil.which('hivexsh'):
            r = run(['hivexsh', hive], stdin=b'cd \\Microsoft\\Windows NT\\CurrentVersion\nlsval\nquit\n')
            text('raw/registry-parser.log', 'hivexsh read-only; returncode=' + str(r['returncode']) + '\n' + r['stderr'])
            if r['returncode'] == 0:
                windows['registry_values'] = registry_values(r['stdout'])
                v = windows['registry_values']
                windows['version_verified'] = bool(v['ProductName'] and (v['CurrentBuild'] or v['CurrentBuildNumber']) and v['CurrentVersion'])
                windows['method'] = 'hivexsh_read_only'
                windows['version_identity'] = {'reported_product_name': v['ProductName'],
                    'build': v['CurrentBuildNumber'] or v['CurrentBuild'], 'revision': v['UBR'],
                    'display_version': v['DisplayVersion'], 'installation_type': v['InstallationType'],
                    'marketing_name_inferred': False}
        if not windows['version_verified']:
            issue('Windows hive present, but authoritative registry fields unavailable; strings are heuristic only.', 12)
            available = bool(shutil.which('strings')) and 'hive_read_error' not in windows
            windows['fallback'] = {'method': 'strings_utf16le' if available else 'unavailable', 'confidence': 'heuristic_unattributed', 'matches': []}
            if available:
                with (RAW / 'strings-errors.log').open('wb') as err:
                    p = subprocess.Popen(['strings', '-a', '-e', 'l', '-t', 'x', str(hive)],
                                         stdout=subprocess.PIPE, stderr=err, text=True, encoding='utf-8', errors='replace')
                    try:
                        for line in p.stdout:
                            if re.search(r'\bWindows (?:11|10|8|7|Vista|XP|Server|2000)\b', line) and len(windows['fallback']['matches']) < 100:
                                windows['fallback']['matches'].append(line.strip()[:512])
                        windows['fallback']['returncode'] = p.wait()
                    finally:
                        p.stdout.close()
                        if p.poll() is None: p.kill(); p.wait()
    bv = [evidence[x]['present'] for x in ['Boot/BCD', 'EFI/Microsoft/Boot/BCD']]
    bcd = True if any(bv) else None if None in bv else False
    boots = any(evidence[x]['present'] for x in ['bootmgr', 'Windows/System32/winload.efi', 'Windows/System32/winload.exe']) or bcd
    artifacts = evidence['Windows']['present'] and header_ok
    windows['presence_assessment'] = ('windows_directory_hive_and_boot_artifacts_present' if artifacts and boots else
                                    'windows_directory_and_hive_present_boot_unverified' if artifacts else
                                    'installation_not_established_from_target')
    windows['bcd_on_target'] = bcd
    if 'hive_read_error' in windows or any(v['present'] is None for v in evidence.values()):
        windows['presence_assessment'] += '_incomplete_inspection'
    windows['version_interpretation'] = 'ProductName alone can mislabel Windows 11; use build, edition and InstallationType. No boot test or registry-log replay was performed.'

global_heap = []
scan_errors = []

def push(heap, row, n):
    item = (row['size_bytes'], row['path'], row)
    if len(heap) < n: heapq.heappush(heap, item)
    elif item[:2] > heap[0][:2]: heapq.heapreplace(heap, item)

def scan(root, scope, profile=True, content=True):
    result = {'scope': scope, 'files': 0, 'logical_bytes': 0, 'allocated_path_bytes': 0,
              'folders': {}, 'skipped_symlinks': 0, 'skipped_special': 0, 'errors': 0}
    heap, todo = [], [root]
    while todo:
        path = todo.pop()
        try:
            s = path.lstat()
            if stat.S_ISLNK(s.st_mode): result['skipped_symlinks'] += 1; continue
            if s.st_dev != target_dev: result['skipped_special'] += 1; continue
            if stat.S_ISDIR(s.st_mode):
                if profile and path != root and path.parent == root:
                    result['folders'].setdefault(path.name, {'files':0, 'logical_bytes':0, 'allocated_path_bytes':0,
                        'category':'application_state' if path.name.casefold() in ('appdata','.cache') else 'user_content_candidate'})
                with os.scandir(path) as it: todo.extend(Path(x.path) for x in it)
                continue
            if not stat.S_ISREG(s.st_mode): result['skipped_special'] += 1; continue
            rel = path.relative_to(root) if path != root else Path(path.name)
            folder = rel.parts[0] if len(rel.parts) > 1 else '.'
            app = profile and (folder.casefold() in ('appdata', '.cache') or rel.name.casefold().startswith('ntuser.') or rel.name.casefold() == 'desktop.ini')
            group = result['folders'].setdefault(folder, {'files': 0, 'logical_bytes': 0, 'allocated_path_bytes': 0,
                                                         'category': 'application_state' if app else 'user_content_candidate'})
            if group['category'] != ('application_state' if app else 'user_content_candidate'): group['category'] = 'mixed'
            for summary in (result, group):
                summary['files'] += 1
                summary['logical_bytes'] += s.st_size
                summary['allocated_path_bytes'] += s.st_blocks * 512
            rpath = '/' + str(path.relative_to(MNT))
            row = {'scope': scope, 'path': rpath, 'path_bytes_base64': base64.b64encode(os.fsencode(rpath)).decode(),
                   'size_bytes': s.st_size, 'allocated_bytes': s.st_blocks * 512, 'mtime_ns': s.st_mtime_ns,
                   '_identity': (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns),
                   'sha256': None, 'hash_status': 'not_selected', 'bytes_hashed': 0}
            if not app and content:
                push(heap, row, TOP)
                push(global_heap, row, max(50, TOP))
        except OSError as e:
            result['errors'] += 1
            if len(scan_errors) < 100: scan_errors.append({'path': str(path.relative_to(MNT)), 'error': str(e)})
    result['largest_files'] = [x[2].copy() for x in sorted(heap, reverse=True)]
    if profile: result['standard_folders'] = {n: next((v for k, v in result['folders'].items() if k.casefold() == n.casefold()), None) for n in STANDARD}
    return result

def inventory_users():
    users.update(status='examined', scope='All regular files in Users, Windows.old/Users and home profiles, plus non-OS root entries; no symlink/junction traversal.',
                 classification='Location-based candidates, not proof of authorship. AppData/.cache/profile hives are summarized but not hashed.',
                 limitations=['Cloud-only data, alternate data streams and symlink/junction targets are not inventoried.',
                              'Allocated totals count paths and can double-count hardlinks/reflinks; they are not physical usage.'],
                 profiles=[], other_data=[], excluded_root_entries=[], skipped_entries=[])
    for tree in ['Users', 'Windows.old/Users', 'home']:
        base = resolve_ci(tree)
        if base and base.is_dir():
            for p in sorted(base.iterdir()):
                if p.is_symlink(): users['skipped_entries'].append({'path':tree+'/'+p.name,'reason':'symlink'})
                elif p.is_dir():
                    template = tree != 'home' and p.name.casefold() in ('default','default user')
                    result = scan(p, tree + '/' + p.name, content=not template)
                    result['profile_kind'] = 'template' if template else 'user_or_shared'
                    users['profiles'].append(result)
                elif p.is_file() and p.name.casefold() != 'desktop.ini':
                    users['other_data'].append(scan(p, 'other:/' + tree + '/' + p.name, False))
    excluded = {x.casefold() for x in ['Users','home','Windows','Windows.old','Program Files','Program Files (x86)',
        'ProgramData','System Volume Information','$Recycle.Bin','Recovery','PerfLogs','Config.Msi','Documents and Settings',
        'Boot','EFI','MSOCache','pagefile.sys','swapfile.sys','hiberfil.sys','bootmgr','BOOTNXT','ntldr','ntdetect.com','boot.ini',
        'bin','sbin','lib','lib32','lib64','usr','etc','var','proc','sys','dev','run','tmp','lost+found','snap']}
    for p in sorted(MNT.iterdir()):
        if p.name.casefold() in excluded or p.name.startswith('$'):
            users['excluded_root_entries'].append(p.name)
        elif p.is_symlink(): users['skipped_entries'].append({'path':p.name,'reason':'symlink'})
        else: users['other_data'].append(scan(p, 'other:/' + p.name, False))
    users['tree_lookups'] = {k:v[1] for k,v in lookups.items() if k in ('Users','Windows.old/Users','home')}
    users['scan_errors'] = scan_errors
    if any(x['errors'] for x in users['profiles'] + users['other_data']): issue('Some user files could not be inventoried; see users_summary.json.', 14)

def hash_files():
    cache = {}
    for row in top[:HASHES]:
        path = MNT / os.fsdecode(base64.b64decode(row['path_bytes_base64'])).lstrip('/')
        fd = None
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            before = os.fstat(fd)
            key = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            if not stat.S_ISREG(before.st_mode) or before.st_dev != target_dev: raise OSError('Unexpected file type/device')
            if key != tuple(row['_identity']): raise OSError('File identity/metadata changed since inventory')
            if target_fs == 'ntfs':
                try:
                    flags = struct.unpack('=I', os.getxattr(fd, 'system.ntfs_attrib')[:4])[0]
                    if flags & (0x400 | 0x1000 | 0x40000 | 0x400000):
                        row['hash_status'] = 'skipped_ntfs_reparse_or_offline'; continue
                except (OSError, struct.error) as e:
                    row['hash_status'] = 'ntfs_attributes_unavailable: ' + str(e)
                    issue('Cannot verify NTFS local-data attributes: ' + row['path'], 14)
                    continue
            if key in cache:
                row.update(sha256=cache[key], hash_status='verified_hardlink_same_inode'); continue
            h = hashlib.sha256()
            while True:
                data = os.read(fd, 4 * 1024 * 1024)
                if not data: break
                h.update(data)
                row['bytes_hashed'] += len(data)
            after = os.fstat(fd)
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or row['bytes_hashed'] != before.st_size:
                raise OSError('File changed or incomplete read')
            row.update(sha256=h.hexdigest(), hash_status='verified_full_file')
            cache[key] = row['sha256']
        except OSError as e:
            row['hash_status'] = 'read_failed: ' + str(e)
            issue('Hash unavailable for ' + row['path'] + ': ' + str(e), 14)
        finally:
            if fd is not None: os.close(fd)

columns = 'NAME,KNAME,PKNAME,TYPE,SIZE,RO,RM,PTTYPE,PARTTYPE,FSTYPE,LABEL,UUID,PARTUUID,MOUNTPOINT,MODEL,SERIAL,TRAN,MAJ:MIN,LOG-SEC,PHY-SEC'
try:
    missing = [x for x in ['lsblk','blkid','file','findmnt','losetup','mount','umount'] if not shutil.which(x)]
    if missing: raise Stop(12, 'Required tools unavailable: ' + ', '.join(missing))
    inventory_raw = run(['lsblk','--all','--bytes','--json','--paths','--output',columns])
    inventory = parsed(inventory_raw, 'lsblk')
    mounts_raw = run(['findmnt','--json','--list','--output','SOURCE,TARGET,FSTYPE,OPTIONS,MAJ:MIN'])
    initial_mounts = parsed(mounts_raw, 'findmnt')
    flat = {x['maj:min']: x for x in flatten(inventory['blockdevices'])}
    target = os.environ['TARGET']
    forced_id = block_id(target) if target else None
    candidates = [n for n in flat.values() if not n.get('children') and n['type'] not in ('loop','rom','zram') and 2700000000000 <= int(n['size'] or 0) <= 3600000000000]
    if target:
        if forced_id not in flat: raise Stop(10, 'TARGET is not an inventoried block device.')
        if flat[forced_id] not in candidates: candidates.append(flat[forced_id])
    tmp = os.path.realpath('/tmp')
    covering = [m for m in initial_mounts['filesystems'] if tmp == m['target'] or tmp.startswith(m['target'].rstrip('/') + '/')]
    covering.sort(key=lambda m: len(m['target']), reverse=True)
    ts = os.stat('/tmp')
    protected = {f'{os.major(ts.st_dev)}:{os.minor(ts.st_dev)}'}
    if covering:
        source_id = block_id(covering[0]['source'].split('[',1)[0])
        if source_id: protected.add(source_id)
        elif covering[0]['fstype'] not in ('tmpfs','ramfs'):
            raise Stop(16, 'Cannot verify /tmp backing storage; no reports written.')
    todo = list(protected)
    while todo:
        identity = todo.pop()
        p = Path('/sys/dev/block') / identity
        underlying = []
        if (p / 'slaves').exists(): underlying += [(x/'dev').read_text().strip() for x in (p/'slaves').iterdir()]
        if (p / 'partition').exists(): underlying.append((p.resolve().parent/'dev').read_text().strip())
        if (p / 'loop/backing_file').exists():
            backing = unescape((p / 'loop/backing_file').read_text().strip())
            bs = os.stat(backing)
            number = bs.st_rdev if stat.S_ISBLK(bs.st_mode) else bs.st_dev
            underlying.append(f'{os.major(number)}:{os.minor(number)}')
        for i in underlying:
            if i not in protected: protected.add(i); todo.append(i)
    proposed = {forced_id} if target else {n['maj:min'] for n in candidates}
    if protected & proposed:
        raise Stop(16, '/tmp resides on a candidate/its backing device. No reports written. Select the verified separate target explicitly.')
except Stop as e:
    print(json.dumps({'exit_code':e.code,'stage':'preflight','error':e.message}))
    sys.exit(e.code)
except Exception as e:
    print(json.dumps({'exit_code':12,'stage':'preflight','error':str(e)}))
    sys.exit(12)
OUT = Path(tempfile.mkdtemp(prefix='drive-inspect-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d_%H%M%S') + '.', dir='/tmp'))
RAW, MNT = OUT/'raw', OUT/'target'
RAW.mkdir()
mountinfo['mountpoint'] = str(MNT)
print('REPORT_DIR=' + str(OUT), flush=True)
text('raw/inventory.log', inventory_raw['stdout'] + inventory_raw['stderr'])
text('raw/mounts-before.log', mounts_raw['stdout'] + mounts_raw['stderr'])

matrix = json.loads(r'''{"requires_secondary_review":true,"strategies":[
{"strategy":"bind_mounts","pros":"Preserves chosen /home paths with low complexity.","cons":"One backing filesystem per directory; no automatic capacity spillover.","checks":["Confirmed UUIDs and mount dependencies","Destination data verified","Ownership, ACLs, xattrs and available space"]},
{"strategy":"per_user_bind_plus_rsync_policy","pros":"Preserves paths; controlled migration with verified copies.","cons":"Copy/move policy needs explicit approval and scheduling; no transparent spillover.","checks":["Quiesced writers","Metadata-compatible destinations","Checksum and workload verification before any source removal"]},
{"strategy":"mergerfs_pooled_mount","pros":"One namespace over existing directories; creation policy can distribute new files.","cons":"No file splitting or automatic rebalancing; one file must fit one branch; cannot guarantee no ENOSPC.","checks":["POSIX home semantics; NTFS is not a default home branch","Branch mounts required before pool/consumers","Duplicate paths and UIDs/ACLs/xattrs","Creation policy, free-space reserve, large downloads and failures","Staged pool separate from /home"]}
]}''')
save('decision_matrix.json', matrix)
text('mount.log', '')
text('README.txt', '''TL;DR: Read-only evidence collection; no reboot, repair, reformat, migration or persistent configuration changes.
Run: sudo bash inspect-drive.sh
Select explicitly when needed: sudo env TARGET=/dev/disk/by-uuid/ACTUAL_UUID bash inspect-drive.sh
Options: TOP_N=20; HASH_COUNT=0..50 (default 50 full-file hashes); DEBUG=1; HOLD_MOUNT=1.
Automatic selection requires exactly one leaf device of 2.7-3.6 trillion bytes; bytes are authoritative.
Mounts are beneath this root-owned 0700 report directory and are removed at exit. With HOLD_MOUNT=1,
only a verified mount with completed collection is retained in the caller's namespace. See mount_verification.json for cleanup.
Existing mounts, loop aliases, swap, holders or inaccessible visible mount namespaces cause refusal, not changes.
If /tmp overlaps a candidate, preflight prints JSON and exits before creating reports; select a separate target explicitly.
The new loop mapping is read-only; original device read-only flags are never changed. Only supported single-device
filesystems are mounted. No LVM/RAID/crypto activation or Btrfs multi-device discovery is attempted.
This prevents writes through this acquisition path; it does not control unrelated privileged writers or drive firmware.
Suppressed recovery can expose an inconsistent old filesystem view. Physical health is not proved by readable files.
SMART is optional and read-only; no self-tests are started. No full surface scan or filesystem repair check is run.
Hash sampling selects whole files, not byte prefixes. It can read substantial data; HASH_COUNT=0 disables hashing.
Cloud placeholders, skipped links, unsupported streams and scan errors are reported; missing evidence is not proof of absence.
Registry results come from the base SOFTWARE hive; transaction logs are not replayed. Build/edition/InstallationType
must accompany ProductName, which alone can mislabel Windows 11. Bootability is never asserted by this script.
Outputs: devices.json, windows_evidence.json, users_summary.json, top_files.csv, mount.log (raw mount commands/results).
Also send status.json, mount_verification.json, devices.txt, summary.txt and health.json if present.
Paste each requested file under its exact filename, or attach those files together. Do not paste just terminal success.
For each required filename, use sudo cat REPORT_DIRECTORY/FILENAME and paste it with that filename as a heading.
Replace REPORT_DIRECTORY with REPORT_DIR. No commands are sent to the specialist automatically.
Files contain personal filenames/device identifiers; no report is transmitted automatically.
Exit codes: 0=complete; 10=no unique target; 11=mount/RO verification failed; 12=parsing/tool unavailable;
13=invalid invocation; 14=incomplete reads; 15=cleanup failed; 16=target unsuitable/in use/writes observed;
130=interrupted; 143=terminated. Partial reports remain available. INT/TERM trigger cleanup; SIGKILL cannot.
Permanent mounting/pooling requires expert review and secondary verification. Dormant templates stage read-only access,
not a writable /home deployment. No reboot is required for this diagnostic or to apply a later reviewed mount plan.
References:
https://man7.org/linux/man-pages/man8/blkid.8.html
https://man7.org/linux/man-pages/man8/losetup.8.html
https://github.com/tuxera/ntfs-3g/wiki/Manual
https://github.com/tuxera/ntfs-3g/wiki/Using-Extended-Attributes
https://docs.kernel.org/admin-guide/ext4.html
https://docs.kernel.org/admin-guide/xfs.html
https://libguestfs.org/hivexsh.1.html
https://learn.microsoft.com/en-us/windows-hardware/manufacture/desktop/configure-uefigpt-based-hard-drive-partitions
https://trapexit.github.io/mergerfs/latest/config/minfreespace/
https://trapexit.github.io/mergerfs/latest/faq/compatibility_and_integration/
''')
flush()

def main():
    global selected, loop, verified, completed, top, TOP, HASHES, mount_id, target_dev, target_fs
    try: TOP, HASHES = int(os.environ['TOP_N']), int(os.environ['HASH_COUNT'])
    except ValueError: raise Stop(13, 'TOP_N and HASH_COUNT must be integers.')
    if not 1 <= TOP <= 200 or not 0 <= HASHES <= 50: raise Stop(13, 'TOP_N=1..200; HASH_COUNT=0..50.')
    state['stage'] = '1_inventory'
    devices.update(schema_version=SCHEMA, blockdevices=inventory['blockdevices'],
                   mounted_state=initial_mounts,
                   selection_range_bytes=[2700000000000,3600000000000], probes=[])
    devices['candidates'] = [n['name'] for n in candidates]
    lines = ['DEVICE\tBYTES\tTYPE\tPTTYPE\tFSTYPE\tLABEL\tUUID\tMOUNTPOINT']
    lines += ['\t'.join(json.dumps(n.get(k), ensure_ascii=True) for k in ['name','size','type','pttype','fstype','label','uuid','mountpoint']) for n in flat.values()]
    text('devices.txt', '\n'.join(lines) + '\n')
    flush()
    state['stage'] = '2_probe_candidates'
    for n in candidates:
        r = run(['blkid','-p','-c','/dev/null','-o','export',n['name']], 'raw/probes.log')
        tags = dict(line.split('=', 1) for line in r['stdout'].splitlines() if '=' in line)
        f = run(['file','-sL','--',n['name']], 'raw/probes.log')
        probe = {'device':n['name'], 'device_id':n['maj:min'], 'blkid_returncode':r['returncode'],
                 'tags':tags, 'file_returncode':f['returncode'], 'file_description':f['stdout'].strip()}
        uuid = tags.get('UUID')
        link = Path('/dev/disk/by-uuid') / uuid if uuid and re.fullmatch(r'[A-Za-z0-9._:-]+', uuid) else None
        probe['uuid_link'] = {'path':str(link) if link else None, 'resolved':os.path.realpath(link) if link and link.exists() else None,
                              'matches_device':bool(link and block_id(link) == n['maj:min'])}
        if shutil.which('disktype'): probe['disktype'] = run(['disktype',n['name']], 'raw/probes.log')
        devices['probes'].append(probe)
    flush()
    if not candidates or (not target and len(candidates) != 1): raise Stop(10, 'No unique approximately 3 TB target. Review devices.json; rerun with TARGET=verified_device.')
    selected = flat[forced_id] if target else candidates[0]
    devices['selected_target'] = selected['name']
    probe = next(x for x in devices['probes'] if x['device_id'] == selected['maj:min'])
    if probe['blkid_returncode'] != 0 or probe['file_returncode'] != 0: raise Stop(12, 'Selected device signatures unavailable/ambiguous; inspect raw/probes.log.')
    fs = probe['tags'].get('TYPE')
    target_fs = fs
    options = {'ntfs':'norecover,no_def_opts','ext2':'','ext3':'noload','ext4':'noload','xfs':'norecovery','vfat':'','exfat':''}
    if fs not in options or selected.get('children') or selected['type'] == 'loop': raise Stop(16, 'Unsupported/container/multi-device target: ' + str(fs) + '; inventory retained, no activation attempted.')
    if fs == 'ntfs' and not shutil.which('ntfs-3g'): raise Stop(12, 'ntfs-3g unavailable; no driver fallback or installation attempted.')
    state['stage'] = '3_read_only_mount'
    assert_unused(selected)
    devices['write_counters_before'] = counters(selected)
    MNT.mkdir(mode=0o700)
    previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        r = run(['losetup','--find','--show','--read-only','--sector-size',str(selected['log-sec']),'--',selected['name']], 'mount.log')
        if re.fullmatch(r'/dev/loop[0-9]+', r['stdout'].strip()):
            loop = r['stdout'].strip()
            mountinfo.update(status='loop_allocated', loop_device=loop, source_device=selected['name'], namespace='caller')
            flush()
    finally: signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
    if r['returncode']: raise Stop(11, 'Cannot create read-only acquisition device; see mount.log.')
    if not loop: raise Stop(11, 'No verifiable loop identity returned; see mount.log.')
    lp = Path('/sys/dev/block') / str(block_id(loop))
    if not re.fullmatch(r'/dev/loop[0-9]+', loop) or (lp / 'ro').read_text().strip() != '1': raise Stop(11, 'Loop read-only verification failed.')
    backing = unescape((lp / 'loop/backing_file').read_text().strip())
    if block_id(backing) != selected['maj:min']: raise Stop(11, 'Loop backing-device identity mismatch.')
    opts = 'ro,nosuid,nodev,noexec' + (',' + options[fs] if options[fs] else '')
    cmd = ['ntfs-3g',loop,str(MNT),'-o',opts] if fs == 'ntfs' else ['mount','-i','-n','-t',fs,'-o',opts,loop,str(MNT)]
    r = run(cmd, 'mount.log')
    if r['returncode']: raise Stop(11, 'Read-only mount failed; recovery/repair was not attempted. See mount.log.')
    try: check = parsed(run(['findmnt','--json','--mountpoint',MNT,'--output','SOURCE,TARGET,FSTYPE,OPTIONS'], 'mount.log'), 'mount verification')
    except Stop as e: raise Stop(11, e.message)
    records = [x for x in proc_mounts(Path('/proc/self/mountinfo').read_text()) if x['target'] == str(MNT)]
    if len(records) != 1: raise Stop(11, 'Mountpoint identity verification failed.')
    m = records[0]
    mount_id = m['id']
    if not {'ro','nosuid','nodev','noexec'} <= set(m['vfs_options']) or 'ro' not in m['fs_options'] or block_id(loop) is None or block_id(m['source']) != block_id(loop):
        raise Stop(11, 'Required read-only/source/mount flags were not established.')
    verified = True
    target_dev = MNT.stat().st_dev
    mountinfo.update(status='verified', source_device=selected['name'], loop_device=loop,
                     requested_options=opts, findmnt=check, kernel_mount=m,
                     namespace='caller', loop_read_only=True)
    sv = os.statvfs(MNT)
    devices['target_capacity'] = {'total_bytes':sv.f_blocks*sv.f_frsize, 'available_bytes':sv.f_bavail*sv.f_frsize,
                                  'free_bytes':sv.f_bfree*sv.f_frsize}
    flush()
    state['stage'] = '4_windows_evidence'
    examine_windows()
    flush()
    state['stage'] = '5_user_inventory'
    inventory_users()
    top = [x[2] for x in sorted(global_heap, reverse=True)]
    flush()
    state['stage'] = '6_hashes_and_health'
    hash_files()
    hashed = {x['path']: x for x in top}
    for group in users['profiles'] + users['other_data']:
        for row in group['largest_files']:
            if row['path'] in hashed:
                row.update({k: hashed[row['path']][k] for k in ('sha256','hash_status','bytes_hashed')})
    health = {'smartctl_available':bool(shutil.which('smartctl')), 'devices':[], 'scope':'Read-only SMART queries only; no self-test/surface scan.'}
    parents, todo = set(), [selected['maj:min']]
    while todo:
        identity = todo.pop()
        if identity in parents: continue
        parents.add(identity)
        n = flat.get(identity, {})
        pk = n.get('pkname')
        if pk and block_id(pk): todo.append(block_id(pk))
        sy = Path('/sys/dev/block') / identity / 'slaves'
        if sy.exists(): todo.extend((p / 'dev').read_text().strip() for p in sy.iterdir())
    if health['smartctl_available']:
        for identity in sorted(parents):
            n = flat.get(identity, {})
            if n.get('type') != 'disk': continue
            r = run(['smartctl','-a','-j','-n','standby,0',n['name']], 'raw/health.log')
            try: payload = json.loads(r['stdout'])
            except ValueError: payload = {'error':r['stderr'], 'status':'unavailable'}
            health['devices'].append({'device':n['name'],'returncode_bitmask':r['returncode'],'result':payload})
    save('health.json', health)
    names = [Path(flat[x]['name']).name for x in parents if x in flat] + [Path(loop).name]
    r = run(['dmesg','--color=never'])
    messages = [s for s in r['stdout'].splitlines() if any(re.search(r'(?<![\w])'+re.escape(n)+r'(?![\w])',s) for n in names)]
    text('kernel_messages.txt', '\n'.join(messages[-200:]) + ('\n'+r['stderr'] if r['returncode'] else '\n'))
    lines = ['SCOPE\tFILES\tLOGICAL_BYTES\tALLOCATED_PATH_BYTES']
    lines += ['\t'.join(map(str,[json.dumps(x['scope'],ensure_ascii=True),x['files'],x['logical_bytes'],x['allocated_path_bytes']])) for x in users['profiles']+users['other_data']]
    text('summary.txt', '\n'.join(lines)+'\nWINDOWS_ASSESSMENT='+windows['presence_assessment']+'\n')
    completed = True

def interrupted(signum, frame): raise Stop(128 + signum, 'Interrupted by signal ' + str(signum))

signal.signal(signal.SIGINT, interrupted)
signal.signal(signal.SIGTERM, interrupted)
rc = 0
try:
    main()
    codes = [x['code'] for x in state['issues']]
    rc = 14 if 14 in codes else 12 if 12 in codes else 0
except Stop as e:
    rc = e.code
    issue(e.message, e.code)
except Exception as e:
    rc = 14
    issue(type(e).__name__ + ': ' + str(e), rc)
    if DEBUG: traceback.print_exc()
finally:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    held = HOLD and verified and completed
    active = [x for x in proc_mounts(Path('/proc/self/mountinfo').read_text()) if x['target'] == str(MNT)]
    owned = len(active) == 1 and owns_loop() and block_id(active[0]['source']) == block_id(loop) and (mount_id is None or active[0]['id'] == mount_id)
    if active and not owned:
        rc = 15
        issue('Mount/loop ownership changed; no cleanup action taken on the replacement.', 15)
    elif active and not held:
        r = run(['umount','--',MNT], 'mount.log')
        if r['returncode']:
            rc = 15
            issue('Unmount failed or mount ownership changed; manual review required. See mount.log.', 15)
    active = [x for x in proc_mounts(Path('/proc/self/mountinfo').read_text()) if x['target'] == str(MNT)]
    if loop and not active:
        backing_path = Path('/sys/dev/block') / str(block_id(loop)) / 'loop/backing_file'
        if backing_path.exists():
            same = selected and block_id(unescape(backing_path.read_text().strip())) == selected['maj:min']
            r = run(['losetup','--detach',loop], 'mount.log') if same else {'returncode':1}
            if r['returncode']: rc = 15; issue('Loop detach failed or ownership changed; see mount.log.', 15)
            else:
                for attempt in range(10):
                    if not backing_path.exists(): break
                    time.sleep(0.1)
                if backing_path.exists(): rc = 15; issue('Loop detach is pending (still referenced); manual review required.', 15)
    mountinfo['retained'] = bool(active)
    owned = len(active) == 1 and owns_loop() and block_id(active[0]['source']) == block_id(loop) and (mount_id is None or active[0]['id'] == mount_id)
    mountinfo['cleanup_commands'] = ([shlex.join(['sudo','umount','--',str(MNT)]), shlex.join(['sudo','losetup','--detach',loop])] if owned else [])
    if selected:
        after = counters(selected)
        devices['write_counters_after'] = after
        before = devices.get('write_counters_before')
        if before and after and any(after[k] != before[k] for k in before):
            if rc != 15: rc = 16
            issue('Original-device write counters changed during acquisition; external writes or inconsistency require review.', 16)
    if rc == 0 and any(x['code'] == 14 for x in state['issues']): rc = 14
    state.update(exit_code=rc, finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(), collection_completed=completed)
    try:
        flush()
        text('status.txt', 'EXIT_CODE='+str(rc)+'\nSTAGE='+state['stage']+'\n'+'\n'.join(x['message'] for x in state['issues'])+'\n')
    except OSError as e:
        if rc not in (15,16): rc = 14
        print(json.dumps({'exit_code':rc,'report_write_failed':str(e),'mount_retained':bool(active)}))
    print('EXIT_CODE=' + str(rc))
sys.exit(rc)
PY

# DORMANT: secondary verification only; choose fstab OR a matching .mount unit.
# UUID=<NTFS_UUID> /srv/windows ntfs-3g ro,norecover,nosuid,nodev,noexec,nofail 0 0
# UUID=<LINUX_UUID_A> /srv/home-a ext4 ro,noload,nosuid,nodev,noexec 0 0
# UUID=<LINUX_UUID_B> /srv/home-b ext4 ro,noload,nosuid,nodev,noexec 0 0
# /etc/systemd/system/srv-windows.mount
# [Unit]
# Description=Reviewed read-only Windows data
# [Mount]
# What=/dev/disk/by-uuid/<NTFS_UUID>
# Where=/srv/windows
# Type=ntfs-3g
# Options=ro,norecover,nosuid,nodev,noexec
# [Install]
# WantedBy=multi-user.target
# mergerfs -o ro,nosuid,nodev,noexec,category.create=mfs,minfreespace=50G /srv/home-a:/srv/home-b /srv/home-pool
