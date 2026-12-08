"""Checked plain-copy backups and offline verification."""
import json
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from .config import load_config
from .integrity import atomic, digest
from .offline import scan
from .server_io import utc_now
from .writer import WriterLock


def overlap(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def inventory(folder):
    result = {}
    for p in sorted(Path(folder).rglob('*')):
        if p.is_symlink():
            raise ValueError('Symlinks are not supported in backups')
        if p.is_file() and p.name != '.writer.lock' and p.relative_to(folder).as_posix() != 'backup.json':
            raw = p.read_bytes()
            result[p.relative_to(folder).as_posix()] = dict(bytes=len(raw), sha256=digest(raw))
    return result


def copy_tree(source, target):
    source = Path(source)
    if not source.is_dir():
        raise ValueError('Source directory missing: ' + str(source))
    for p in source.rglob('*'):
        if p.is_symlink():
            raise ValueError('Symlinks are not supported in backups')
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('.writer.lock'))


def local_config(folder):
    """Use relocated paths in memory only; backup config and pin remain evidence."""
    config = load_config(Path(folder) / 'config.json')
    config.paths.ledgers = str(Path(folder) / 'ledgers')
    config.paths.install = str(Path(folder) / 'install')
    config.paths.state = str(Path(folder) / 'state')
    config.foundation.path = str(Path(folder) / 'foundation' / Path(config.foundation.path).name)
    return config


def copy_check(folder):
    config = local_config(folder)
    # The original pin path is deliberately preserved in a backup. Validate it
    # against original config, while hashing the copied foundation offline.
    result, _ = scan(config)
    pin = json.loads((Path(folder) / 'install/foundation.json').read_bytes())
    raw = json.loads((Path(folder) / 'config.json').read_bytes())
    metadata = json.loads((Path(folder) / 'backup.json').read_bytes())
    original_path = (Path(metadata['source']['config']).parent / raw['foundation']['path']).resolve()
    if pin.get('path') == str(original_path):
        for finding in list(result['findings']):
            if finding['kind'] == 'foundation':
                reasons = finding['reason'].split('; ')
                reasons = [r for r in reasons if r != 'foundation_path_changed']
                if reasons:
                    finding['reason'] = '; '.join(reasons)
                else:
                    result['findings'].remove(finding)
    result['passed'] = not result['findings']
    return result


def external_references(config):
    result = {'capture.transcripts': config.capture.transcripts}
    for name in ('wakes.json', 'cursors.json'):
        path = Path(config.paths.state) / name
        if path.exists():
            # Preserve every reference and its surrounding context verbatim.
            result['state/' + name] = json.loads(path.read_bytes())
    return result


def backup(config, config_path, destination=None, accept=False):
    destination = destination or config.backup.default_dir
    if not destination:
        raise ValueError('backup requires a destination or backup.default_dir')
    destination = Path(destination).resolve()
    sources = dict(config=str(Path(config_path).resolve()), **config.paths.model_dump())
    for name in ('ledgers', 'install', 'state'):
        if overlap(destination, sources[name]):
            raise ValueError('Backup trees overlap')
    if overlap(destination, sources['config']) or overlap(destination, config.foundation.path):
        raise ValueError('Backup destination overlaps config or foundation')
    check = scan(config)[0]
    if not check['passed'] and not accept:
        raise ValueError('Source integrity findings; use --accept-findings')
    made_at = utc_now()
    final = destination / (config.agent + '-' + made_at.replace(':', '-'))
    if final.exists():
        raise ValueError('Backup already exists')
    destination.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.partial-', dir=destination))
    try:
        copy_tree(Path(config.paths.ledgers) / config.agent, temporary / 'ledgers' / config.agent)
        for name in ('install', 'state'):
            if name == 'state' and not Path(sources[name]).exists():
                (temporary / name).mkdir()
            else:
                copy_tree(sources[name], temporary / name)
        shutil.copy2(config_path, temporary / 'config.json')
        (temporary / 'foundation').mkdir()
        shutil.copy2(config.foundation.path, temporary / 'foundation' / Path(config.foundation.path).name)
        metadata = dict(agent=config.agent, made_at=made_at, source=sources,
                        files=inventory(temporary), latest_manifest=check['latest_manifest'],
                        check=check, external_references=external_references(config))
        atomic(temporary / 'backup.json', metadata)
        temporary.rename(final)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return dict(folder=str(final), **metadata)


def verify_unlocked(folder):
    folder = Path(folder).resolve()
    metadata = json.loads((folder / 'backup.json').read_bytes())
    actual = inventory(folder)
    expected = metadata['files']
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    changed = sorted(k for k in set(actual) & set(expected) if actual[k] != expected[k])
    try:
        check = copy_check(folder)
    except (OSError, ValueError, KeyError) as error:
        check = dict(passed=False, findings=[dict(kind='backup_invalid', reason=str(error))])
    return dict(passed=not (missing or extra or changed) and check['passed'],
                missing=missing, extra=extra, changed=changed, check=check)


def verify_backup(folder):
    folder = Path(folder).resolve()
    metadata = json.loads((folder / 'backup.json').read_bytes())
    with WriterLock(folder / 'ledgers' / metadata['agent']):
        return verify_unlocked(folder)
