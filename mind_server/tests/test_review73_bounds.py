import pytest
from mind_server.server import MindServer
from mind_server.budgets import size


@pytest.mark.asyncio
async def test_schema_error_never_echoes_large_value(config):
    server = MindServer(config)
    secret = 'sensitive-marker-' * 7000
    try:
        answer = await server.call_tool('recent_observations', {'limit':secret})
        assert answer['refused'] and len(answer['reason']) <= 300
        assert 'limit' in answer['reason'] and 'integer' in answer['reason']
        assert 'sensitive-marker' not in str(answer)
        assert size(answer) <= config.limits.answer_bytes
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_large_success_keeps_prefix_and_count(config, monkeypatch):
    import mind_server.sealing as sealing
    ids = ['thr_'+str(i).zfill(16) for i in range(2000)]
    server = MindServer(config)
    def fake(store, **kwargs):
        kwargs['landed'].extend(ids)
        return dict(kept=ids, manifest='man_fixture', seal='obs_fixture')
    monkeypatch.setattr(sealing,'seal',fake)
    try:
        result = await server.call_tool('seal',dict(keep=[],learned='yes',not_owed='none'))
        assert size(result) <= config.limits.answer_bytes
        assert result['kept'] == ids[:len(result['kept'])]
        assert result['kept_count'] == len(ids)
        assert result['left_out'] == len(ids)-len(result['kept'])
        from test_t8_wake import records
        assert records(server,'audit')[-1]['landed'] == ids
    finally:
        server.store.close()
