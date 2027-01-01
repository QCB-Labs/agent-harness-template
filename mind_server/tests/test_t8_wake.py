import json
from pathlib import Path
import pytest
from mind_server.server import MindServer
from mind_server.state import ledger_rows
from mind_server import sealing
from mind_server.wake import accept_findings
from mind_server.writer import WriterLock
from types import SimpleNamespace


def records(server, name):
    path = server.store.root / (name + '.jsonl')
    return list(ledger_rows(path)) if path.exists() else []


def restart(server, config, advance=True):
    server.store.close()
    if advance:
        config.session.wake += 1
        config.session.session += '-next'
    return MindServer(config)


def accepted(config):
    root = Path(config.paths.ledgers) / config.agent
    with WriterLock(root):
        return accept_findings(SimpleNamespace(config=config, root=root))


@pytest.mark.parametrize('damage', ['prefix', 'append', 'chain', 'canaries', 'missing', 'short'])
def test_wake_byte_checks(config, damage):
    server = MindServer(config)
    server.observe(raw='original bytes')
    server.seal([], 'words', 'no debts')
    path = server.store.root / 'observations.jsonl'
    server.store.close()
    if damage == 'prefix':
        path.write_bytes(path.read_bytes().replace(b'original bytes', b'altered! bytes'))
    elif damage == 'append':
        from mind_server.server_io import append_json
        append_json(path, dict(kind='observation', id='obs_extra', content={'raw': 'later'}))
    elif damage == 'chain':
        path = path.with_name('manifests.jsonl')
        path.write_bytes(path.read_bytes().replace(b'"previous":null', b'"previous":"broken"'))
    elif damage == 'canaries':
        path = Path(config.paths.install) / 'canaries.json'
        registry = json.loads(path.read_bytes())
        registry['observations'] = 'a' * 64
        path.write_text(json.dumps(registry))
    elif damage == 'missing':
        path.unlink()
    else:
        path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
    config.session.wake += 1
    server = MindServer(config)
    answer = server.whoami()
    if damage == 'append':
        assert answer['passed'] and not answer['findings']
    else:
        expected = {'prefix': 'prefix_hash', 'chain': 'manifest_chain', 'canaries': 'canaries',
                    'missing': 'ledger_missing', 'short': 'ledger_short'}[damage]
        assert not answer['passed'] and any(f['kind'] == expected for f in answer['findings'])
    server.store.close()


@pytest.mark.parametrize('same_wake', [True, False])
def test_recover_between_manifest_and_seal(config, monkeypatch, same_wake):
    server = MindServer(config)
    original = sealing.seal_observation
    def crash(*args, **kwargs):
        raise RuntimeError('crash after manifest')
    with monkeypatch.context() as patch:
        patch.setattr(sealing, 'seal_observation', crash)
        with pytest.raises(RuntimeError):
            server.seal([], 'closing lesson', 'NONE', checked='checked promises')
    old_wake = config.session.wake
    server = restart(server, config, advance=not same_wake)
    server.whoami()
    seals = [r for r in records(server, 'observations') if 'seal' in r['content']]
    assert len(seals) == 1
    seal = seals[0]
    assert seal['content']['seal']['wake'] == old_wake
    assert seal['content']['seal']['recovered']
    assert seal['content']['seal']['recovered_in'] == config.session.wake
    assert seal['author'] == config.session.model_dump()
    assert seal['content']['raw'] == 'Learned: closing lesson\nNot owed: NONE\nChecked: checked promises'
    before = len(records(server, 'observations'))
    server.whoami()
    assert len(records(server, 'observations')) == before
    server = restart(server, config, advance=False)
    server.whoami()
    assert len([r for r in records(server, 'observations') if 'seal' in r['content']]) == 1
    server.store.close()


def test_unsealed_wake_recovery_and_manifest_resource(config):
    server = MindServer(config)
    old_wake = config.session.wake
    server.observe(raw='unsealed')
    server = restart(server, config)
    answer = server.whoami()
    assert any(f['kind'] == 'missing_seal' and f['wake'] == old_wake for f in answer['findings'])
    manifest = records(server, 'manifests')[-1]
    assert manifest['wake'] == old_wake and manifest['closing']['emergency']
    seal = [r for r in records(server, 'observations') if 'seal' in r['content']][-1]
    assert seal['content']['seal']['recovered']
    assert seal['content']['seal']['recovered_in'] == config.session.wake
    result = server.manifest()
    assert result['manifest'] == manifest and result['check']['findings'] == answer['findings']
    assert result['bytes'] > 0
    wake_checks = [r for r in records(server, 'observations') if 'check' in r['content']]
    assert len(wake_checks) == 1
    assert wake_checks[0]['provenance']['source']['kind'] == 'system'
    assert not wake_checks[0]['external_origin'] and wake_checks[0]['route'] == 'server'
    server.store.close()


def damaged_unsealed(config):
    server = MindServer(config)
    server.observe(raw='original')
    server.seal([], 'words', 'no debts')
    config.session.wake += 1
    server.observe(raw='unsealed')
    path = server.store.root / 'observations.jsonl'
    server.store.close()
    path.write_bytes(path.read_bytes().replace(b'original', b'changed!'))
    config.session.wake += 1
    return MindServer(config)


@pytest.mark.parametrize('change_after_accept', [False, True])
def test_exact_operator_acceptance(config, change_after_accept):
    server = damaged_unsealed(config)
    first = server.whoami()
    assert any(f['kind'] == 'recovery_blocked' for f in first['findings'])
    assert len(records(server, 'manifests')) == 1
    server.store.close()
    name = accepted(config)
    acceptance = json.loads((Path(config.paths.state) / name).read_bytes())
    assert acceptance['findings'] == first['findings']
    assert 'manifests' in acceptance['ledgers'] and 'audit' in acceptance['ledgers']
    if change_after_accept:
        path = Path(config.paths.ledgers) / config.agent / 'observations.jsonl'
        path.write_bytes(path.read_bytes().replace(b'changed!', b'changed?'))
    server = MindServer(config)
    result = server.whoami()
    if change_after_accept:
        assert len(records(server, 'manifests')) == 1
        assert not any(f.get('status') == 'accepted' for f in result['findings'])
    else:
        manifest = records(server, 'manifests')[-1]
        assert len(records(server, 'manifests')) == 2 and manifest['accepted'] == name
        assert all(f['status'] == 'accepted' for f in result['findings'])
    server.store.close()


def test_findings_order_and_cached_check(config):
    server = damaged_unsealed(config)
    Path(config.foundation.path).write_bytes(b'changed foundation')
    result = server.whoami()
    kinds = [f['kind'] for f in result['findings']]
    assert kinds.index('prefix_hash') < kinds.index('foundation') < kinds.index('missing_seal') < kinds.index('recovery_blocked')
    Path(config.foundation.path).unlink()
    again = server.whoami()
    assert any(f.get('reason') == 'foundation_unreadable' for f in again['findings'])
    server.store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('damage', ['observations', 'manifests', 'audit', 'canary_missing', 'canary_changed'])
async def test_required_write_ledger_fail_closed(config, damage):
    server = MindServer(config)
    server.seal([], 'words', 'no debts')
    root = server.store.root
    server.store.close()

    if damage in ('observations', 'manifests', 'audit'):
        (root / (damage + '.jsonl')).unlink()
    else:
        path = root / 'observations.jsonl'
        lines = path.read_bytes().splitlines(keepends=True)
        if damage == 'canary_missing':
            del lines[1]
        else:
            row = json.loads(lines[1])
            row['value'] = '0' * 32
            lines[1] = (json.dumps(row) + '\n').encode()
        path.write_bytes(b''.join(lines))
    before = {p.name: p.read_bytes() for p in root.glob('*.jsonl')}
    config.session.wake += 1
    config.layers.L1 = config.layers.L2 = config.layers.L3 = False
    server = MindServer(config)
    assert server.store.integrity_failed
    result = await server.call_tool('whoami', {})
    assert not result['passed']
    assert any(f['kind'] in ('required_ledger_missing', 'required_canary_failed') for f in result['findings'])
    for tool in await server.list_tools():
        if tool.name != 'whoami':
            assert (await server.call_tool(tool.name, {}))['failed_check'] == 'integrity_failed'
    for read in (server.foundation, server.manifest, server.open_threads, server.open_commitments):
        assert read()['failed_check'] == 'integrity_failed'
    assert before == {p.name: p.read_bytes() for p in root.glob('*.jsonl')}
    states = list(Path(config.paths.state).glob('integrity-*.json'))
    assert states and json.loads(states[-1].read_bytes())['findings'] == result['findings']
    server.store.close()


def test_accept_command_locks_and_preserves_ledgers(config, config_path, monkeypatch):
    from mind_server.cli import main
    server = MindServer(config)
    monkeypatch.setattr('sys.argv', ['mind-server', '--config', str(config_path), 'accept-findings'])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    before = {p.name: p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    server.store.close()
    main()
    assert before == {p.name: p.read_bytes() for p in server.store.root.glob('*.jsonl')}
    path = next(Path(config.paths.state).glob('accepted-*.json'))
    content = json.loads(path.read_bytes())
    from mind_server.integrity import digest
    assert content['findings'] == []
    assert content['ledgers'] == {name[:-6]: dict(offset=len(data), sha256=digest(data)) for name, data in before.items()}


def test_missing_nonrequired_ledger_is_not_recreated(config):
    server = MindServer(config)
    server.seal([], 'words', 'no debts')
    path = server.store.root / 'tokens.jsonl'
    server.store.close()
    path.unlink()
    server = MindServer(config)
    assert not path.exists()
    assert any(f['kind'] == 'ledger_missing' and f['ledger'] == 'tokens' for f in server.whoami()['findings'])
    server.store.close()


@pytest.mark.parametrize('shape', [[], {'kind': 'manifest', 'previous': None}])
def test_invalid_manifest_shape_preserved(config, shape):
    server = MindServer(config)
    path = server.store.root / 'manifests.jsonl'
    server.store.close()
    from mind_server.server_io import append_json
    append_json(path, shape)
    before = {p.name: p.read_bytes() for p in path.parent.glob('*.jsonl')}
    server = MindServer(config)
    assert server.store.integrity_failed
    assert any(f['kind'] == 'required_ledger_invalid' for f in server.whoami()['findings'])
    assert before == {p.name: p.read_bytes() for p in path.parent.glob('*.jsonl')}
    server.store.close()


def test_accepted_chain_new_baseline(config):
    server = MindServer(config)
    server.seal([], 'words', 'no debts')
    config.session.wake += 1
    server.observe(raw='unsealed')
    path = server.store.root / 'manifests.jsonl'
    server.store.close()
    path.write_bytes(path.read_bytes().replace(b'"previous":null', b'"previous":"broken"'))
    config.session.wake += 1
    name = accepted(config)
    server = MindServer(config)
    server.whoami()
    assert records(server, 'manifests')[-1]['accepted'] == name
    server = restart(server, config, advance=False)
    result = server.whoami()
    chains = [f for f in result['findings'] if f['kind'] == 'manifest_chain']
    assert chains and all(f['status'] == 'accepted' for f in chains)
    assert not any(f['kind'] == 'recovery_blocked' for f in result['findings'])
    server.store.close()
