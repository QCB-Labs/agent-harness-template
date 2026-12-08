import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import pytest


def fixture_store(tmp_path):
    root = tmp_path / 'ledgers'
    root.mkdir()
    return SimpleNamespace(root=root, config=SimpleNamespace(paths=SimpleNamespace(state=str(tmp_path / 'state'))),
                           manifests=[], integrity_findings=[], integrity_failed=False)


def put(store, data, name='observations'):
    path = store.root / (name + '.jsonl')
    path.write_bytes(b'{"kind":"ledger_header"}\n' + data)
    return path


def rows(path):
    result = []
    for line in path.read_bytes().splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get('kind') == 'torn':
            result.append(record)
    return result


def test_tail_ranges_preserve_bytes_and_repeat(tmp_path):
    from mind_server.torn import repair, skipped_offsets
    store = fixture_store(tmp_path)
    path = put(store, b'{"kind":"observation","id":"obs_old"}\n{cut\n\n{"cut')
    original = path.read_bytes()
    repair(store)
    assert path.read_bytes().startswith(original + b'\n')
    record, = rows(path)
    assert len(record['ranges']) == 3
    for item in record['ranges']:
        fragment = original[item['offset']:item['offset'] + item['length']]
        assert hashlib.sha256(fragment).hexdigest() == item['sha256']
        saved = Path(store.config.paths.state) / 'torn' / f"observations-{item['offset']}-{item['sha256']}.bin"
        assert saved.read_bytes() == fragment
    assert skipped_offsets(path.read_bytes()) == {r['offset'] for r in record['ranges']}
    before = path.read_bytes()
    repair(store)
    assert path.read_bytes() == before


@pytest.mark.parametrize('phase', ['a', 'b', 'c'])
def test_crash_at_phase_repaired_next_start(tmp_path, phase):
    from mind_server.torn import repair, skipped_offsets
    store = fixture_store(tmp_path)
    path = put(store, b'{cut\n{"cut')
    original = path.read_bytes()
    def crash(at):
        if at == phase:
            raise RuntimeError('injected crash')
    with pytest.raises(RuntimeError, match='injected crash'):
        repair(store, phase_hook=crash)
    repair(store)
    assert path.read_bytes().startswith(original)
    assert len(rows(path)) == 1
    assert skipped_offsets(path.read_bytes())


def test_crash_during_torn_append_extends_whole_run(tmp_path, monkeypatch):
    import mind_server.torn as torn
    store = fixture_store(tmp_path)
    path = put(store, b'{cut')
    original = torn.append_json
    def cut(destination, record):
        with destination.open('ab') as stream:
            stream.write(b'{"kind":"torn","ranges":[')
        raise RuntimeError('cut append')
    monkeypatch.setattr(torn, 'append_json', cut)
    with pytest.raises(RuntimeError):
        torn.repair(store)
    monkeypatch.setattr(torn, 'append_json', original)
    torn.repair(store)
    record, = rows(path)
    assert len(record['ranges']) == 2
    assert len(torn.skipped_offsets(path.read_bytes())) == 2


@pytest.mark.parametrize('case', ['middle', 'offset', 'manifests', 'shape', 'null', 'hash'])
def test_nonrepairable_damage_never_writes(tmp_path, case):
    from mind_server.torn import repair
    store = fixture_store(tmp_path)
    path = put(store, b'{cut', 'manifests' if case == 'manifests' else 'observations')
    if case == 'middle':
        path.write_bytes(path.read_bytes() + b'\n{"kind":"observation"}\n')
    elif case == 'offset':
        store.manifests = [{'ledgers': {'observations': {'offset': path.stat().st_size}}}]
    elif case in ('shape', 'null'):
        path.write_bytes(path.read_bytes().split(b'{cut')[0] + (b'[]\n' if case == 'shape' else b'null\n'))
    elif case == 'hash':
        offset = len(b'{"kind":"ledger_header"}\n')
        record = {'kind': 'torn', 'ranges': [{'offset': offset, 'length': 4, 'sha256': '0' * 64}]}
        path.write_bytes(path.read_bytes() + b'\n' + json.dumps(record).encode() + b'\n')
    put(store, b'{also-cut', 'other')
    before = {p.name: p.read_bytes() for p in store.root.glob('*.jsonl')}
    with pytest.raises(ValueError):
        repair(store)
    assert before == {p.name: p.read_bytes() for p in store.root.glob('*.jsonl')}
    assert not (Path(store.config.paths.state) / 'torn').exists()


@pytest.mark.parametrize('blocked', ['finding', 'required'])
def test_blocking_check_prevents_repair(tmp_path, blocked):
    from mind_server.torn import repair
    store = fixture_store(tmp_path)
    path = put(store, b'{cut')
    if blocked == 'finding':
        store.integrity_findings = [{'kind': 'prefix_hash'}]
    else:
        store.integrity_failed = True
    before = path.read_bytes()
    repair(store)
    assert path.read_bytes() == before
    assert not Path(store.config.paths.state).exists()


def test_range_cannot_hide_valid_or_partial_line(tmp_path):
    from mind_server.torn import skipped_offsets
    line = b'{"kind":"observation"}\n'
    record = {'kind': 'torn', 'ranges': [{'offset': 0, 'length': len(line), 'sha256': hashlib.sha256(line).hexdigest()}]}
    with pytest.raises(ValueError):
        skipped_offsets(line + json.dumps(record).encode() + b'\n')


def test_startup_repairs_and_resent_event_lands_once(config):
    from mind_server.server import MindServer
    from mind_server.observations import ingest
    from mind_server.state import ledger_rows
    server=MindServer(config)
    server.seal([], 'fixture', 'fixture')
    path=server.store.root/'observations.jsonl'
    with path.open('ab') as stream: stream.write(b'{"kind":"observation","event":')
    before=path.read_bytes()
    server.store.close(); server=MindServer(config)
    try:
        assert not server.store.integrity_failed
        request=dict(key='test',channel='tool:fixture.read',source={'kind':'site'},raw='value',event=dict(client='fixture',conversation='c',call='1',part=0),status='delivered',route='hook')
        first=ingest(server.store,**request); second=ingest(server.store,**request)
        assert first['outcome']=='new' and second['outcome']=='duplicate'
        assert first['id']==second['id']
        assert path.read_bytes().startswith(before)
        assert len([r for r in ledger_rows(path) if r.get('event')])==1
        assert len(rows(path))==1
    finally: server.store.close()
