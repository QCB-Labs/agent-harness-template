import hashlib
import json
from pathlib import Path
import pytest
from mind_server.config import Channel
from mind_server.server import MindServer
from mind_server.observations import ingest
from mind_server.store import Refused


def records(server):
    return [r for r in map(json.loads, (server.store.root / 'observations.jsonl').read_text(encoding='utf-8').splitlines()[1:]) if r.get('kind') != 'canary']


@pytest.mark.asyncio
async def test_defaults_immutable_audit(config):
    server = MindServer(config)
    result = await server.call_tool('observe', {'raw': 'verbatim é'})
    record = records(server)[0]
    assert result == {'id': record['id'], 'at': record['at']}
    assert record == {'kind': 'observation', 'id': result['id'], 'at': result['at'],
                      'author': config.session.model_dump(), 'domain': ['self'], 'derived_from': [],
                      'provenance': {'type': 'direct_observation', 'channel': 'model_report', 'source': {'kind': 'unknown', 'id': config.session.session}},
                      'authority': {'instruction': False, 'factual_evidence': True}, 'external_origin': True,
                      'lifecycle': 'active', 'content': {'raw': 'verbatim é'}, 'event': None, 'status': 'delivered', 'route': 'model', 'carried_types': ['direct_observation']}
    before = (server.store.root / 'observations.jsonl').read_bytes()
    assert (await server.call_tool('update', {'id': result['id'], 'raw': 'changed'}))['refused']
    assert (server.store.root / 'observations.jsonl').read_bytes() == before
    audit = json.loads(server.audit_path.read_text().splitlines()[-2])
    assert audit['landed'] == [result['id']] and audit['output'] == result


@pytest.mark.asyncio
@pytest.mark.parametrize('field', ['channel', 'source', 'kind', 'provenance', 'authority', 'derived_from', 'external_origin'])
async def test_extra_tool_fields(config, field):
    server = MindServer(config)
    result = await server.call_tool('observe', {'raw': 'x', field: 'forged'})
    assert result['failed_check'] == 'schema'
    assert records(server) == []
    schema = next(tool for tool in await server.list_tools() if tool.name == 'observe').inputSchema
    assert schema['additionalProperties'] is False
    assert set(schema['properties']) == {'raw', 'bytes_ref', 'domain'}


@pytest.mark.parametrize('field', ['kind', 'provenance', 'authority'])
def test_ingest_cannot_set_trusted_fields(config, field):
    server = MindServer(config)
    with pytest.raises(TypeError):
        ingest(server.store, channel='fixture', source={}, raw='x', **{field: 'forged'})


def test_channels_event_and_domain(config):
    config.channels['private_thought'] = Channel(domain=['self'], own=True)
    server = MindServer(config)
    event = {'client': 'fixture', 'conversation': 'c', 'call': '1', 'part': 0}
    for channel in ['private_thought', 'memory', 'unknown']:
        ingest(server.store, key='test', channel=channel, source={'kind': 'unknown'},
               raw='x', event=dict(event, call=channel), status='delivered', route='boundary')
    own, memory, unknown = records(server)
    assert own['external_origin'] is False
    assert memory['external_origin'] is True and unknown['external_origin'] is True
    assert own['domain'] == ['self'] and unknown['domain'] == ['system']
    assert all(r['event'] == dict(event, call=r['provenance']['channel']) and r['provenance']['source'] == {'kind': 'unknown'} for r in records(server))


@pytest.mark.asyncio
async def test_inline_boundary_and_blob_reuse(config):
    config.limits.max_inline_bytes = 4
    server = MindServer(config)
    await server.call_tool('observe', {'raw': 'éé'})
    await server.call_tool('observe', {'raw': 'ééx'})
    first, second = records(server)
    assert first['content'] == {'raw': 'éé'}
    digest = hashlib.sha256('ééx'.encode()).hexdigest()
    assert second['content'] == {'bytes_ref': {'sha256': digest, 'path': 'blobs/' + digest}}
    blob = server.store.root / 'blobs' / digest
    assert blob.read_bytes() == 'ééx'.encode()
    stamp = blob.stat().st_mtime_ns
    result = await server.call_tool('observe', {'bytes_ref': {'sha256': digest}})
    assert result['id'] and records(server)[-1]['content'] == second['content']
    await server.call_tool('observe', {'raw': 'ééx'})
    assert blob.stat().st_mtime_ns == stamp


@pytest.mark.asyncio
@pytest.mark.parametrize('digest', ['../x', 'C:/outside', 'A' * 64, 'a' * 63])
async def test_bad_digest_schema(config, digest):
    result = await MindServer(config).call_tool('observe', {'bytes_ref': {'sha256': digest}})
    assert result['failed_check'] == 'schema'


@pytest.mark.asyncio
@pytest.mark.parametrize('args', [{'raw': 42}, {'raw': None}, {'bytes_ref': None}, {'raw': 'x', 'domain': None},
                                 {'raw': 'x', 'domain': 'self'}, {'bytes_ref': {'sha256': 'a' * 64, 'path': '../x'}}])
async def test_invalid_tool_types(config, args):
    result = await MindServer(config).call_tool('observe', args)
    assert result['failed_check'] == 'schema'


@pytest.mark.asyncio
async def test_missing_mismatch_and_escape(config, tmp_path):
    server = MindServer(config)
    digest = 'a' * 64
    args = {'bytes_ref': {'sha256': digest}}
    assert (await server.call_tool('observe', args))['failed_check'] == 'invalid_blob'
    path = server.store.root / 'blobs' / digest
    path.parent.mkdir()
    path.write_bytes(b'wrong hash')
    assert (await server.call_tool('observe', args))['failed_check'] == 'invalid_blob'
    for path in ['../x', str(tmp_path / 'outside'), 'blobs/../../escape']:
        with pytest.raises(Refused):
            server.store.resolve_blob(path)


@pytest.mark.asyncio
@pytest.mark.parametrize('args', [{}, {'raw': 'x', 'bytes_ref': {'sha256': 'a' * 64}}])
async def test_content_choice(config, args):
    assert (await MindServer(config).call_tool('observe', args))['failed_check'] == 'content_choice'


@pytest.mark.asyncio
async def test_layer_off_still_refuses_durably(config):
    config.layers.L1 = False
    server = MindServer(config)
    result = await server.call_tool('observe', {'raw': 'x'})
    assert result['failed_check'] == 'layer_disabled'
    refusal = json.loads((server.store.root / 'refusals.jsonl').read_text().splitlines()[-1])
    assert set(refusal) == {'kind', 'id', 'at', 'author', 'content'}
    assert refusal['content']['failed_check'] == 'layer_disabled'
    audit = json.loads(server.audit_path.read_text().splitlines()[-1])
    assert audit['refused'] == [refusal['id']] and audit['output'] == result
