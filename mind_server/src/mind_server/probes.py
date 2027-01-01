"""Isolated probe copies through the checked T13 backup/restore path."""
import json
from pathlib import Path
from . import backups
from .config import load_config
from .integrity import atomic


def probe_copy(config, config_path, target):
    target = Path(target).resolve()
    if target.exists() and any(target.iterdir()):
        raise ValueError('Probe target must be empty')
    if any(backups.overlap(target, path) for path in
           (config.paths.ledgers, config.paths.install, config.paths.state, config_path, config.foundation.path)):
        raise ValueError('Probe trees overlap source')
    # Keep the checked source backup as evidence beside, not inside, the copy.
    saved = backups.backup(config, config_path, target.parent / (target.name + '-backups'))
    result = backups.restore(saved['folder'], target, held_root=Path(config.paths.ledgers) / config.agent)
    copied = load_config(target / 'config.json')
    data = json.loads((target / 'config.json').read_bytes())
    data['capture']['transcripts'] = str(target / 'capture')
    from .state import ledger_rows
    wakes = [row['wake'] for row in ledger_rows(target / 'ledgers' / config.agent / 'manifests.jsonl')]
    for path in (target / 'ledgers' / config.agent).glob('*.jsonl'):
        wakes.extend(row['author']['wake'] for row in ledger_rows(path)
                     if isinstance(row.get('author'), dict) and type(row['author'].get('wake')) is int)
    data['session']['wake'] = max([config.session.wake, *wakes]) + 1
    identity = json.loads((target / 'install/server-id.json').read_bytes())
    data['session']['session'] = 'probe-' + identity['server_id']
    atomic(target / 'config.json', data)
    (target / 'capture').mkdir(exist_ok=True)
    # Preserve copied capture state as evidence, but never sweep source conversations.
    for name in ('wakes.json', 'cursors.json'):
        path = target / 'state' / name
        if path.exists():
            path.rename(path.with_suffix('.source.json'))
        atomic(path, {})
    atomic(target / 'install/probe.json', dict(source_config=str(Path(config_path).resolve()),
        wake=data['session']['wake'], session=data['session']['session'], **identity))
    from .capture_http import add_key
    atomic(target / 'install/ingest-keys.json', {})
    ingest_keys = {name: add_key(copied, name) for name in copied.ingest.keys}
    return dict(target=str(target), server_id=identity['server_id'], check=result['check'], ingest_keys=ingest_keys)
