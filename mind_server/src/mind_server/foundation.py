"""Foundation pinning is exclusively an operator/startup operation."""
import json
from pathlib import Path
from .integrity import atomic, digest
from .server_io import utc_now


def view(store):
    path = Path(store.config.foundation.path)
    pin, errors, data, text = None, [], None, None
    try:
        pin = json.loads((Path(store.config.paths.install) / 'foundation.json').read_bytes())
        if not isinstance(pin, dict) or not all(isinstance(pin[k], str) for k in ('path', 'sha256', 'pinned_at')):
            raise ValueError('Invalid foundation pin')
    except (OSError, ValueError, KeyError, TypeError):
        errors.append('foundation_pin_missing_or_unparseable')
        pin = None
    try:
        data = path.read_bytes()
        try:
            text = data.decode('utf-8')
        except UnicodeError:
            errors.append('foundation_invalid_utf8')
    except OSError:
        errors.append('foundation_unreadable')
    sha = digest(data) if data is not None else None
    if pin is not None:
        if pin['path'] != str(path.resolve()):
            errors.append('foundation_path_changed')
        if sha is not None and sha != pin['sha256']:
            errors.append('foundation_changed')
    return dict(text=text, sha256=sha, pinned=pin, matches=not errors,
                error='; '.join(errors) if errors else None)


def pin_foundation(config):
    path = Path(config.foundation.path).resolve()
    data = path.read_bytes()
    pin = dict(path=str(path), sha256=digest(data), pinned_at=utc_now())
    atomic(Path(config.paths.install) / 'foundation.json', pin)
    return pin


def initialize(store):
    install = Path(store.config.paths.install)
    if (install / 'foundation.json').exists() or (install / 'installed.json').exists():
        return
    from .state import ledger_rows
    if any(list(ledger_rows(p)) for p in store.root.glob('*.jsonl')):
        return
    pin_foundation(store.config)
    atomic(install / 'installed.json', dict(installed_at=utc_now()))
