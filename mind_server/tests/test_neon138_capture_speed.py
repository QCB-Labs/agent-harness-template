"""Neon 138 capture-speed verification tests: integrity, index parity, single-pass refresh, sweep batching, and benchmark."""
import asyncio
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import socket
import statistics
import threading
import time

import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from mind_server.auth import register_key
from mind_server.capture import rebuild, key as event_key
from mind_server.capture_http import add_key, register
from mind_server.config import Capture
from mind_server.observations import ingest, write_observation
from mind_server.offline import scan as offline_scan
from mind_server.sealing import manifests
from mind_server.server import MindServer
from mind_server.store import Refused
from mind_server.sweep import sweep
from mind_server.wake import refresh


def _ingest_body(server, call, raw='capture payload', **extra):
    body = dict(
        server_id=server.sessions.server_id,
        channel='memory',
        source={'kind': 'unknown'},
        raw=raw,
        event=dict(client='fixture', conversation='c', call=call, part=0),
        status='delivered',
        route='hook',
    )
    body.update(extra)
    return body


@pytest.mark.asyncio
async def test_mid_wake_tamper_ordinary_write(config, monkeypatch):
    """Test 1: capture -> flip a byte in observations.jsonl (same length) -> capture -> 503 integrity_failed, nothing appended."""
    from mind_server import wake as wake_mod
    server = MindServer(config)
    token = add_key(config, 'test')
    headers = {'Authorization': 'Bearer ' + token}
    app = server.streamable_http_app()
    try:
        server.observe(raw='sealed original text')
        server.seal([], 'wake one', 'no debts')
        config.session.wake += 1
        config.session.session = 'wake-2'

        refresh_calls = []
        real_refresh = wake_mod.refresh

        def tracked_refresh(store):
            refresh_calls.append(1)
            return real_refresh(store)

        monkeypatch.setattr(wake_mod, 'refresh', tracked_refresh)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            r1 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'cap-1', raw='first capture'))
            assert r1.status_code == 200
            # Fast path: healthy capture must not invoke full refresh().
            assert len(refresh_calls) == 0

            obs_path = server.store.root / 'observations.jsonl'
            before_stat = obs_path.stat()
            # Ensure Windows NTFS coarse mtime tick advances for an ordinary write.
            time.sleep(0.03)
            tampered = obs_path.read_bytes().replace(b'sealed original text', b'sealed TAMPERED text', 1)
            assert len(tampered) == before_stat.st_size
            obs_path.write_bytes(tampered)
            assert obs_path.stat().st_mtime_ns != before_stat.st_mtime_ns

            r2 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'cap-2', raw='second capture'))
            assert r2.status_code == 503
            assert r2.json()['failed_check'] == 'integrity_failed'
            assert len(refresh_calls) >= 1
            assert obs_path.read_bytes() == tampered
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_mid_wake_tamper_utime_restored(config):
    """Test 2: capture -> flip a byte in sealed prefix, restore times -> capture -> seal and whoami both fail, no manifest written."""
    server = MindServer(config)
    token = add_key(config, 'test')
    headers = {'Authorization': 'Bearer ' + token}
    app = server.streamable_http_app()
    try:
        server.observe(raw='sealed prefix payload')
        server.seal([], 'wake one', 'no debts')
        config.session.wake += 1
        config.session.session = 'wake-2'
        before_manifests = len(manifests(server.store))

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            r1 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'u-1', raw='before tamper'))
            assert r1.status_code == 200

            obs_path = server.store.root / 'observations.jsonl'
            st = obs_path.stat()
            tampered = obs_path.read_bytes().replace(b'sealed prefix payload', b'sealed TAMPER payload', 1)
            assert len(tampered) == st.st_size
            obs_path.write_bytes(tampered)
            os.utime(obs_path, ns=(st.st_atime_ns, st.st_mtime_ns))

            # verify_fast() sees unchanged (ino, size, mtime_ns), so capture 2 lands on fast path.
            r2 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'u-2', raw='after utime tamper'))
            assert r2.status_code == 200

        # Without calling whoami first, seal must run full refresh() and refuse with no manifest written.
        with pytest.raises(Refused) as err:
            server.seal([], 'should fail', 'no debts')
        assert err.value.check == 'integrity_failed'
        assert len(manifests(server.store)) == before_manifests

        # whoami must also report prefix_hash and passed=False.
        who = server.whoami()
        assert not who['passed']
        assert any(f['kind'] == 'prefix_hash' and f['ledger'] == 'observations' for f in who['findings'])
        assert len(manifests(server.store)) == before_manifests
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_mid_wake_blob_tamper_between_captures(config):
    """Test 3: ingest blob -> corrupt blob between captures -> read_blob, whoami, and seal all fail."""
    config.limits.max_inline_bytes = 64
    server = MindServer(config)
    token = add_key(config, 'test')
    headers = {'Authorization': 'Bearer ' + token}
    app = server.streamable_http_app()
    try:
        big_text = 'blob payload ' + ('z' * 200)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            r1 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'blob-1', raw=big_text))
            assert r1.status_code == 200
            obs_id = r1.json()['id']

            sha = hashlib.sha256(big_text.encode('utf-8')).hexdigest()
            blob_path = server.store.root / 'blobs' / sha
            assert blob_path.exists()
            blob_path.write_bytes(b'corrupted blob bytes')

            # Capture 2 does not re-hash blobs on the fast path.
            r2 = await client.post('/ingest', headers=headers, json=_ingest_body(server, 'blob-2', raw='small'))
            assert r2.status_code == 200

        # read_blob fails with blob_damaged.
        rb = await server.call_tool('read_blob', {'observation_id': obs_id})
        assert rb['failed_check'] == 'blob_damaged'

        # seal fails with integrity_failed and writes no manifest.
        with pytest.raises(Refused) as err:
            server.seal([], 'closing', 'no debts')
        assert err.value.check == 'integrity_failed'
        assert len(manifests(server.store)) == 0

        # whoami fails with blob_hash.
        who = server.whoami()
        assert not who['passed']
        assert any(f['kind'] == 'blob_hash' and f['blob'] == sha for f in who['findings'])
    finally:
        server.store.close()


def test_index_parity_and_restart(config, monkeypatch):
    """Test 5: in-memory event_index, observation_records, and seen_ids match capture.rebuild() and survive restart."""
    from mind_server import store as store_mod
    server = MindServer(config)
    try:
        # 1. New capture + duplicate
        e1 = dict(client='antigravity', conversation='c', call='call-1', part=0)
        r1 = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                    event=e1, raw='hello', status='generated', route='boundary')
        assert r1['outcome'] == 'new'
        dup = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                     event=e1, raw='hello', status='generated', route='boundary')
        assert dup['outcome'] == 'duplicate'
        # Status transition generated -> delivered
        st = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                    event=e1, raw='hello', status='delivered', route='hook')
        assert st['outcome'] == 'status'

        # 2. Variant + variant_duplicate
        var = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                     event=e1, raw='hello-variant', status='delivered', route='hook')
        assert var['outcome'] == 'variant'
        vdup = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                      event=e1, raw='hello-variant', status='delivered', route='hook')
        assert vdup['outcome'] == 'variant_duplicate'

        # 3. missing_result -> delivered resolution
        e2 = dict(client='antigravity', conversation='c', call='call-2', part=0)
        ph = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                    event=e2, raw=None, status='missing_result', route='hook')
        assert ph['outcome'] == 'new'
        res = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                     event=e2, raw='arrived', status='delivered', route='sweep')
        assert res['outcome'] == 'new'

        # 4. Alias (sweep step-5 followed by hook with real call id at step=5)
        e_fallback = dict(client='antigravity', conversation='c', call='step-5', part=0)
        e_real = dict(client='antigravity', conversation='c', call='real-call-5', part=0)
        ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
               event=e_fallback, raw='from sweep', status='delivered', route='sweep', step=5)
        aliased = ingest(server.store, key='test', channel='memory', source={'kind': 'unknown'},
                         event=e_real, raw=None, status='missing_result', route='hook', step=5)
        assert aliased['outcome'] == 'duplicate'

        # 5. id_collision refused without corrupting indexes
        before_obs = (server.store.root / 'observations.jsonl').read_bytes()
        with monkeypatch.context() as m:
            m.setattr(store_mod, 'record_id', lambda *args: r1['id'])
            with pytest.raises(Refused) as err:
                server.store.record({'raw': 'collide'}, fields={})
            assert err.value.check == 'id_collision'
        assert (server.store.root / 'observations.jsonl').read_bytes() == before_obs

        # Compare live in-memory indexes directly against reference capture.rebuild()
        live_index = deepcopy(server.store.event_index)
        live_records = deepcopy(server.store.observation_records)
        live_seen = set(server.store.seen_ids['observations'])

        ref_records = rebuild(server.store)
        ref_index = server.store.event_index
        assert live_records == ref_records
        assert live_index == ref_index
        assert r1['id'] in live_seen and var['id'] in live_seen and ph['id'] in live_seen and res['id'] in live_seen
        assert event_key(e_real) in live_index

        # Restart and verify identical rebuilt indexes
        server.store.close()
        server = MindServer(config)
        assert server.store.observation_records == live_records
        assert server.store.event_index == live_index
        assert server.store.seen_ids['observations'] == live_seen
    finally:
        server.store.close()


@pytest.mark.parametrize('damage', ['corrupted_middle', 'torn_tail', 'broken_canary', 'broken_manifest'])
def test_single_pass_refresh_matches_offline_scan(config, monkeypatch, damage):
    """Test 6: single-pass refresh() reads each ledger once, hashes each blob once, and matches offline.scan() findings."""
    config.limits.max_inline_bytes = 64
    server = MindServer(config)
    try:
        blob_text = 'shared blob content ' + ('b' * 200)
        server.observe(raw=blob_text)
        server.observe(raw=blob_text, domain=['world'])  # second reference to same blob sha256
        server.observe(raw='middle marker line')
        server.seal([], 'wake one', 'no debts')
        config.session.wake += 1
        server.observe(raw='tail marker line')

        # Verify clean single-pass read count before injecting damage.
        reads = []
        real_read_bytes = Path.read_bytes

        def counting_read(self):
            reads.append(self)
            return real_read_bytes(self)

        with monkeypatch.context() as m:
            m.setattr(Path, 'read_bytes', counting_read)
            clean_findings = refresh(server.store)
        assert clean_findings == []
        obs_reads = [p for p in reads if p.name == 'observations.jsonl']
        blob_reads = [p for p in reads if p.parent.name == 'blobs']
        assert len(obs_reads) == 1
        assert len(blob_reads) == 1  # shared blob hashed once even though referenced twice

        # Now inject damage and compare refresh() vs offline.scan().
        obs_path = server.store.root / 'observations.jsonl'
        man_path = server.store.root / 'manifests.jsonl'
        if damage == 'corrupted_middle':
            lines = obs_path.read_bytes().splitlines(keepends=True)
            lines[2] = b'{not-valid-json\n'
            obs_path.write_bytes(b''.join(lines))
        elif damage == 'torn_tail':
            with obs_path.open('ab') as stream:
                stream.write(b'{"kind":"observation","cut":')
        elif damage == 'broken_canary':
            lines = obs_path.read_bytes().splitlines(keepends=True)
            row = json.loads(lines[1])
            row['value'] = '0' * 32
            lines[1] = (json.dumps(row) + '\n').encode('utf-8')
            obs_path.write_bytes(b''.join(lines))
        elif damage == 'broken_manifest':
            man_path.write_bytes(man_path.read_bytes().replace(b'"previous":null', b'"previous":"deadbeef"'))

        r_findings = refresh(server.store)
        r_kinds = {f['kind'] for f in r_findings}

        # Close writer lock only for offline check? offline.scan does not take WriterLock directly.
        o_result, _ = offline_scan(config)
        o_kinds = {f['kind'] for f in o_result['findings']}

        assert not o_result['passed']
        assert bool(r_findings)

        if damage == 'corrupted_middle':
            assert 'prefix_hash' in r_kinds and 'prefix_hash' in o_kinds
            assert 'parse_failure' in r_kinds and 'ledger_invalid' in o_kinds
            assert server.store.integrity_failed
        elif damage == 'torn_tail':
            assert 'parse_failure' in r_kinds and 'ledger_invalid' in o_kinds
            assert server.store.integrity_failed
        elif damage == 'broken_canary':
            assert 'required_canary_failed' in r_kinds and 'required_canary_failed' in o_kinds
            assert 'prefix_hash' in r_kinds and 'prefix_hash' in o_kinds
            assert server.store.integrity_failed
        elif damage == 'broken_manifest':
            assert 'manifest_chain' in r_kinds and 'manifest_chain' in o_kinds
            assert 'manifest_id' in r_kinds and 'manifest_id' in o_kinds
    finally:
        server.store.close()


def test_sweep_batches_cursor_writes_and_respects_durability(config, tmp_path, monkeypatch):
    """Step 5 check: sweep writes cursors.json once per batch and never passes an undurable observation."""
    import mind_server.sweep as sweep_mod
    from mind_server import observations as obs_mod
    config.capture = Capture(sweeper='fixture', transcripts=str(tmp_path))
    config.ingest.keys['test'].can = ['wake']
    transcript = tmp_path / 'fixture.jsonl'
    rows = [dict(step=i, call=str(i), tool='fixture.read', result=f'val-{i}') for i in range(1, 6)]
    transcript.write_bytes(b''.join((json.dumps(r) + '\n').encode() for r in rows))
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(wake=config.session.wake, conversation='c', client='fixture', transcript='fixture.jsonl'))
        writes = []
        real_atomic = sweep_mod.atomic

        def counting_atomic(p, data):
            writes.append((p, deepcopy(data)))
            return real_atomic(p, data)

        with monkeypatch.context() as m:
            m.setattr(sweep_mod, 'atomic', counting_atomic)
            assert sweep(server.store, config.session.wake) == []
        # 5 steps swept, only 1 cursors.json write.
        assert len(writes) == 1
        assert len(server.store.observation_records) == 5

        # Append 2 more steps; fail the second one and verify cursor stops after the first durable step.
        extra = [dict(step=6, call='6', tool='fixture.read', result='val-6'),
                 dict(step=7, call='7', tool='fixture.read', result='val-7')]
        with transcript.open('ab') as stream:
            for r in extra:
                stream.write((json.dumps(r) + '\n').encode())
        after_step6_offset = transcript.stat().st_size - len((json.dumps(extra[1]) + '\n').encode())

        real_trusted = obs_mod.trusted_ingest
        def fail_on_7(store, **body):
            if body.get('step') == 7:
                raise OSError('disk full on step 7')
            return real_trusted(store, **body)

        writes.clear()
        with monkeypatch.context() as m:
            m.setattr(obs_mod, 'trusted_ingest', fail_on_7)
            m.setattr(sweep_mod, 'atomic', counting_atomic)
            gaps = sweep(server.store, config.session.wake)
        assert gaps and len(writes) == 1
        saved = json.loads((Path(config.paths.state) / 'cursors.json').read_bytes())['c']
        assert saved['offset'] == after_step6_offset
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_benchmark_10mb_100_blobs_concurrent_burst(config):
    """Test 7: >= 10 MB store with 100+ blobs; 20 concurrent /ingest + whoami + propose; 0 timeouts, median /ingest < 50 ms."""
    config.layers.L2 = True
    config.ingest.keys['test'].can = ['wake']

    # Build >= 10 MB genuine sealed store with 120 blobs (~90 KB each) + 240 inline observations across 3 wakes.
    server = MindServer(config)
    for w in range(3):
        if w > 0:
            server.seal([], f'learned wake {w}', 'no debts')
            config.session.wake += 1
            config.session.session = f'bench-wake-{config.session.wake}'
        server.store.starting = True
        try:
            for i in range(40):
                write_observation(server.store, channel='memory', source={'kind': 'unknown'},
                                  raw=f'wake={w} blob={i} ' + ('x' * 90000),
                                  event={'client': 'bench', 'conversation': f'c{w}', 'call': f'b{w}-{i}', 'part': 0},
                                  status='delivered', route='hook')
            for i in range(80):
                write_observation(server.store, channel='memory', source={'kind': 'unknown'},
                                  raw=f'wake={w} inline={i} ' + ('y' * 5000),
                                  event={'client': 'bench', 'conversation': f'c{w}', 'call': f'i{w}-{i}', 'part': 0},
                                  status='delivered', route='hook')
        finally:
            server.store.starting = False
    server.seal([], 'learned final setup wake', 'no debts')
    config.session.wake += 1
    config.session.session = f'bench-wake-{config.session.wake}'
    seed_obs = server.observe(raw='seed for propose')['id']
    server.store.close()

    root = Path(config.paths.ledgers) / config.agent
    total_bytes = sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
    blob_count = len(list((root / 'blobs').glob('*')))
    assert total_bytes >= 10 * 1024 * 1024
    assert blob_count >= 100

    token = add_key(config, 'test')
    priv = Ed25519PrivateKey.generate()
    register_key(config, base64.b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode())

    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    config.bind.port = port

    t_start = time.perf_counter()
    server = MindServer(config)
    startup_ms = (time.perf_counter() - t_start) * 1000
    app = server.streamable_http_app()
    uv_cfg = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error')
    uv = uvicorn.Server(uv_cfg)
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    while not uv.started:
        await asyncio.sleep(0.02)

    try:
        base = f'http://127.0.0.1:{port}'
        headers = {'Authorization': 'Bearer ' + token}
        async with httpx.AsyncClient(base_url=base, timeout=5.0) as client:
            ch = (await client.post('/session/challenge')).json()['challenge']
            msg = f'mind-server.session.v1:{config.agent}:{server.sessions.server_id}:{ch}'.encode()
            sig = base64.b64encode(priv.sign(msg)).decode()
            mcp_tok = (await client.post('/session/open', json={'challenge': ch, 'signature': sig})).json()['session']
            mcp_hdr = {'Authorization': 'Bearer ' + mcp_tok, 'Accept': 'application/json, text/event-stream'}
            init = await client.post('/mcp', headers=mcp_hdr, json={
                'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                'params': {'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'bench', 'version': '1'}}})
            assert init.status_code == 200
            mcp_hdr['MCP-Session-Id'] = init.headers['mcp-session-id']

            # Steady-state /ingest timing (20 HTTP /ingest calls over loopback)
            steady_times = []
            for i in range(20):
                s0 = time.perf_counter()
                r0 = await client.post('/ingest', headers=headers, json=dict(
                    server_id=server.sessions.server_id, channel='memory', source={'kind': 'unknown'},
                    raw=f'steady payload {i}', event=dict(client='bench', conversation='live', call=f'steady-{i}', part=0),
                    status='delivered', route='hook'))
                steady_times.append((time.perf_counter() - s0) * 1000)
                assert r0.status_code == 200
            steady_median_ms = statistics.median(steady_times)
            steady_p95_ms = sorted(steady_times)[int(0.95 * len(steady_times)) - 1]

            ingest_times, timeouts, errors = [], 0, 0

            async def one_ingest(i):
                nonlocal timeouts, errors
                body = dict(
                    server_id=server.sessions.server_id, channel='memory', source={'kind': 'unknown'},
                    raw=f'burst {i}', event=dict(client='bench', conversation='live', call=f'live-{i}', part=0),
                    status='delivered', route='hook')
                s = time.perf_counter()
                try:
                    resp = await client.post('/ingest', headers=headers, json=body, timeout=1.0)
                    ingest_times.append((time.perf_counter() - s) * 1000)
                    if resp.status_code != 200:
                        errors += 1
                except httpx.TimeoutException:
                    timeouts += 1
                    ingest_times.append((time.perf_counter() - s) * 1000)

            async def call_mcp(req_id, tool_name, arguments, to=2.0):
                s = time.perf_counter()
                try:
                    r = await client.post('/mcp', headers=mcp_hdr, timeout=to, json={
                        'jsonrpc': '2.0', 'id': req_id, 'method': 'tools/call',
                        'params': {'name': tool_name, 'arguments': arguments}})
                    return (time.perf_counter() - s) * 1000, r.status_code == 200, r.text
                except httpx.TimeoutException:
                    return (time.perf_counter() - s) * 1000, False, 'TIMEOUT'

            t_burst = time.perf_counter()
            results = await asyncio.gather(
                *(one_ingest(i) for i in range(20)),
                call_mcp(2, 'whoami', {}),
                call_mcp(3, 'propose', {'kind': 'percept', 'record': {
                    'domain': ['world'], 'derived_from': [seed_obs],
                    'provenance': {'type': 'interpretation', 'source': {'kind': 'self'}},
                    'content': {'reading': 'bench percept'}}}),
            )
            burst_ms = (time.perf_counter() - t_burst) * 1000
            whoami_ms, whoami_ok, _ = results[-2]
            propose_ms, propose_ok, _ = results[-1]
            burst_median_ms = statistics.median(ingest_times)
            burst_p95_ms = sorted(ingest_times)[int(0.95 * len(ingest_times)) - 1]
            print(f'\n[BENCHMARK] store={total_bytes/1024/1024:.2f} MB blobs={blob_count} startup={startup_ms:.1f} ms')
            print(f'[BENCHMARK] steady /ingest (20 HTTP): median={steady_median_ms:.1f} ms, min={min(steady_times):.1f} ms, p95={steady_p95_ms:.1f} ms, max={max(steady_times):.1f} ms')
            print(f'[BENCHMARK] burst (20 concurrent /ingest + whoami + propose): wall={burst_ms:.1f} ms | timeouts={timeouts} errors={errors}')
            print(f'[BENCHMARK] burst /ingest queue latency: median={burst_median_ms:.1f} ms, min={min(ingest_times):.1f} ms, p95={burst_p95_ms:.1f} ms, max={max(ingest_times):.1f} ms')
            print(f'[BENCHMARK] burst whoami={whoami_ms:.1f} ms (ok={whoami_ok}) | propose={propose_ms:.1f} ms (ok={propose_ok})')

            assert timeouts == 0
            assert errors == 0
            assert whoami_ok
            assert propose_ok
            assert steady_median_ms < 50.0
    finally:
        uv.should_exit = True
        thread.join(timeout=10)
        server.store.close()


def test_validate_header_works_on_an_offline_view(config):
    """The agent's offline recovery validates headers through a plain view (31 Dec, 83 recovery tests)."""
    from types import SimpleNamespace
    from mind_server.store import Store
    server = MindServer(config)
    root = server.store.root
    server.store.close()
    view = SimpleNamespace(config=config, root=root, integrity_failed=False)
    for path in root.glob('*.jsonl'):
        Store._validate_header(view, path)
