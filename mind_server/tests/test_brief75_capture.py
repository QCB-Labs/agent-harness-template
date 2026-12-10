import json
from pathlib import Path
import shutil

import httpx
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import add_key, register
from mind_server.observations import ingest
from mind_server.capture import rebuild
from mind_server.sweep import sweep


def test_probe_transcript_and_hook_identity(config, tmp_path):
    source = Path(__file__).parent / 'fixtures/antigravity'
    fixture = tmp_path / 'conversation'
    shutil.copytree(source, fixture)
    config.capture.sweeper = 'antigravity'
    config.ingest.keys['test'].can = ['wake']
    config.ingest.keys['test'].channels += ['tool:probe.echo']
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(wake=1, client='antigravity', conversation='c',
                 transcript=str(fixture / 'logs/transcript_full.jsonl')))
        event = dict(client='antigravity', conversation='c', call='real-hook-call', part=0)
        ingest(server.store, key='test', channel='tool:probe.echo', source={'kind':'site'},
               event=event, step=2, status='missing_result', route='hook', args={'text':'hello hook'})
        assert sweep(server.store, 1, fallback=True) == []
        rows = list(rebuild(server.store).values())
        delivered = [row for row in rows if row['status'] == 'delivered' and not row['content'].get('missing')]
        assert len(delivered) == 4
        first = next(row for row in delivered if row['step'] == 2)
        assert first['event'] == event
        assert first['content']['raw'] == 'echo: hello hook [probe-marker-7f3a]'
        assert next(row for row in delivered if row['step'] == 8)['event']['call'] == 'step-8'
        big = next(row for row in delivered if row['step'] == 4)
        raw = server.store.resolve_blob(big['content']['bytes_ref']['path']).read_text()
        assert len(raw) > 40000
        before = len(rows)
        sweep(server.store, 1, fallback=True)
        assert len(rebuild(server.store)) == before
    finally:
        server.store.close()


def test_post_placeholder_cannot_replace_boundary(config):
    from mind_server.observations import trusted_ingest
    server = MindServer(config)
    try:
        body = dict(channel='tool:fixture.read', source={'kind':'site'},
            event=dict(client='antigravity', conversation='c', call='call', part=0), step=2)
        first = trusted_ingest(server.store, **body, raw='answer', status='generated', route='boundary')
        post = trusted_ingest(server.store, **body, raw=None, status='missing_result', route='hook')
        assert post['id'] == first['id']
        assert len(rebuild(server.store)) == 1
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_wrong_install_capture_refused(config):
    server = MindServer(config)
    try:
        token = add_key(config, 'test')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.streamable_http_app()), base_url='http://test') as client:
            result = await client.post('/ingest', headers={'Authorization':'Bearer '+token}, json=dict(
                server_id='other-install', channel='tool:fixture.read', source={'kind':'site'},
                event=dict(client='antigravity', conversation='probe', call='1', part=0),
                status='delivered', raw='leak', route='hook'))
            assert result.json()['failed_check'] == 'wrong_install'
            assert not rebuild(server.store)
    finally:
        server.store.close()
