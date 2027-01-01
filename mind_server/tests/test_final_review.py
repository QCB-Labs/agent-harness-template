import pytest

from mind_server.capture_http import register
from mind_server.server import MindServer
from mind_server.state import ledger_rows
from mind_server.store import Refused


def rows(server, ledger):
    path = server.store.root / f'{ledger}.jsonl'
    return list(ledger_rows(path)) if path.exists() else []


def registration(server, number, conversation):
    return register(server.store, 'test', dict(wake=number, conversation=conversation,
                    client='fixture', transcript='transcript.jsonl'))


@pytest.fixture
def server(config):
    config.ingest.keys['test'].can = ['wake']
    config.layers.L2 = config.layers.L3 = True
    server = MindServer(config)
    try:
        yield server
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_rollover_refuses_active_wake_then_rejects_stale_calls(server):
    registration(server, 1, 'old')
    with pytest.raises(Refused):
        registration(server, 1, 'overlap')
    server.observe(raw='working')
    with pytest.raises(Refused) as refused:
        registration(server, 2, 'new')
    assert refused.value.check == 'wake_overlap'
    assert not rows(server, 'manifests')
    assert server.config.session.session == 'old'
    server.seal([], 'learned', 'nothing')
    registration(server, 2, 'new')
    from mind_server.auth import conversation
    binding = conversation.set('old')
    try:
        assert (await server.call_tool('observe', {'raw': 'stale'}))['failed_check'] == 'wrong_conversation'
    finally:
        conversation.reset(binding)


def thread():
    return dict(kind='thread', record=dict(domain=['world'],
        provenance=dict(type='inference', source=dict(kind='self')),
        content=dict(question='What follows?', closes_when='Answered', default_if_untouched='Drop')))


def test_seal_prevalidates_keep_before_drain(server):
    first = thread()
    invalid = dict(kind='thread', record={})
    with pytest.raises(Refused, match=r'keep\[1\]'):
        server.seal([first, invalid], 'learned', 'nothing')
    assert not rows(server, 'threads')
    assert not rows(server, 'manifests')
    result = server.seal([first], 'learned', 'nothing')
    assert len(result['kept']) == len(rows(server, 'threads')) == 1


def test_seal_retries_without_duplicate_keep(server, monkeypatch):
    from mind_server import sealing
    checkpoint = sealing.checkpoint
    def interrupt(*args, **kwargs):
        raise OSError('interrupted')
    monkeypatch.setattr(sealing, 'checkpoint', interrupt)
    with pytest.raises(OSError, match='interrupted'):
        server.seal([thread()], 'learned', 'nothing')
    monkeypatch.setattr(sealing, 'checkpoint', checkpoint)
    result = server.seal([thread()], 'learned', 'nothing')
    assert len(result['kept']) == len(rows(server, 'threads')) == 1


def test_seal_retry_drains_events_arriving_after_interrupted_checkpoint(server, monkeypatch, tmp_path):
    from mind_server import sealing
    from mind_server.capture import rebuild
    from mind_server.observations import ingest
    server.config.capture.sweeper = 'fixture'
    server.config.capture.transcripts = str(tmp_path)
    (tmp_path / 'transcript.jsonl').write_bytes(b'')
    registration(server, 1, 'c')

    def interrupt(*args, **kwargs):
        raise OSError('interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(sealing, 'checkpoint', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            server.seal([], 'learned', 'nothing')
    ingest(server.store, key='test', channel='tool:fixture.read', source={'kind': 'site'}, raw='payload',
           event=dict(client='fixture', conversation='c', call='1', part=0), status='generated', route='boundary')
    server.seal([], 'learned', 'nothing')
    drained = rows(server, 'manifests')[0]['drained']
    assert (drained['capture'], drained['boundary'], drained['unconfirmed']) == ('incomplete', 1, 1)
    assert [row['status'] for row in rebuild(server.store).values()] == ['unconfirmed']


@pytest.mark.parametrize('name, data', [('closing-2.json', '{'), ('closing-old.json', '{}'),
                                        ('closing-2.json', '{"author": {}}')])
def test_damaged_closing_is_an_integrity_finding(config, name, data):
    from pathlib import Path
    first = MindServer(config)
    first.store.close()
    state = Path(config.paths.state)
    state.mkdir(exist_ok=True)
    (state / name).write_text(data, encoding='utf-8')
    restarted = MindServer(config)
    try:
        result = restarted.whoami()
        assert not result['passed']
        assert dict(kind='closing_invalid', path=name) in result['findings']
        assert not rows(restarted, 'manifests')
    finally:
        restarted.store.close()


@pytest.mark.asyncio
async def test_capture_body_cap_and_deadline():
    import asyncio
    from mind_server.capture_http import read_body
    class Oversize:
        async def stream(self):
            yield b'x' * 5
    class Stalled:
        async def stream(self):
            await asyncio.Event().wait()
            yield b''
    with pytest.raises(ValueError):
        await read_body(Oversize(), maximum=4)
    with pytest.raises(TimeoutError):
        await read_body(Stalled(), seconds=0.01)


@pytest.mark.asyncio
async def test_drain_uses_initial_snapshot_for_this_wake(server):
    import asyncio
    from mind_server.capture_http import wait_for_capture
    loop = asyncio.get_running_loop()
    initial, unrelated, later = [loop.create_future() for _ in range(3)]
    server.capture_pending.update({initial: 1, unrelated: 2})
    task = asyncio.create_task(wait_for_capture(server, 1))
    await asyncio.sleep(0)
    server.capture_pending[later] = 1
    initial.set_result(None)
    await asyncio.wait_for(task, 0.2)
    assert not unrelated.done() and not later.done()


def test_recall_searches_blob_content_and_ignores_storage_metadata(server):
    raw = 'secret-blob-needle ' * server.config.limits.max_inline_bytes
    observation = server.observe(raw=raw)
    result = server.recall('secret-blob-needle', ledgers=['observations'])
    assert [row['id'] for row in result['records']] == [observation['id']]
    assert 'null_token' not in result
    ref = rows(server, 'observations')[-1]['content']['bytes_ref']
    assert not server.recall(ref['sha256'], ledgers=['observations'])['records']


def claim(evidence, content):
    return dict(domain=['world'], derived_from=evidence, provenance=dict(
        type='inference', source=dict(kind='self')), content=content)


def absence_record(server):
    result = server.recall('never appears', ledgers=['observations'])
    record = claim([], {'statement': 'No result', 'space': {
        key: result['space'][key] for key in ('ledgers', 'kinds', 'since', 'include_superseded')}})
    return dict(record, claim_type='absence', null_token=result['null_token'])


@pytest.mark.parametrize('include_observation', [False, True])
def test_absence_root_does_not_support_positive_belief(server, include_observation):
    record = absence_record(server)
    if include_observation:
        record['derived_from'] = [server.observe(raw='Unspecific context')['id']]
    absence = server.propose('belief', record)
    with pytest.raises(Refused, match='Required evidence chain'):
        server.propose('belief', claim([absence['id']], {'statement': 'There is one'}))


def test_seal_authority_remains_nonfactual_in_derivation(server):
    seal = server.seal([], 'closing commentary', 'nothing')
    result = server.propose('percept', claim([seal['seal']], {'reading': 'Commentary'}))
    assert rows(server, 'percepts')[-1]['id'] == result['id']
    assert not rows(server, 'percepts')[-1]['authority']['factual_evidence']


def test_transcript_may_not_escape_root(server, tmp_path):
    server.config.capture.transcripts = str(tmp_path / 'transcripts')
    with pytest.raises(Refused, match='outside the configured scope'):
        register(server.store, 'test', dict(wake=1, conversation='outside',
                 client='fixture', transcript='../out.jsonl'))


def test_token_usable_after_same_wake_restart(server):
    config = server.config
    registration(server, 1, 'resumed')
    record = absence_record(server)
    server.store.close()
    restarted = MindServer(config)
    try:
        assert 'id' in restarted.propose('belief', record)
    finally:
        restarted.store.close()


def test_malformed_wake_registry_is_reported(server):
    from pathlib import Path
    config = server.config
    server.store.close()
    Path(config.paths.state).mkdir(exist_ok=True)
    (Path(config.paths.state) / 'wakes.json').write_text('{', encoding='utf-8')
    restarted = MindServer(config)
    try:
        result = restarted.whoami()
        assert not result['passed']
        assert {'kind': 'wake_registry_invalid'} in result['findings']
    finally:
        restarted.store.close()


def test_startup_reports_overlapping_open_registrations(server):
    from pathlib import Path
    from mind_server.capture_http import mapping
    from mind_server.integrity import atomic
    config = server.config
    registration(server, 1, 'older')
    registry = dict(mapping(server.store), newer=dict(
        wake=2, conversation='newer', client='fixture', transcript='transcript.jsonl'))
    atomic(Path(config.paths.state) / 'wakes.json', registry)
    server.store.close()
    restarted = MindServer(config)
    try:
        result = restarted.whoami()
        assert not result['passed']
        assert dict(kind='wake_registration_overlap', wakes=[1, 2]) in result['findings']
        assert not rows(restarted, 'manifests')
    finally:
        restarted.store.close()
