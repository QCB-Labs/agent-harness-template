"""Rehearsal 3 (30 Dec, real Antigravity): the mind's own resource reads and the sealed label."""
import pytest

from mind_server.antigravity import tool_name
from mind_server.capture_http import register
from mind_server.server import MindServer


@pytest.fixture
def server(config):
    config.ingest.keys['test'].can = ['wake']
    server = MindServer(config)
    try:
        yield server
    finally:
        server.store.close()


def test_mind_resource_reads_are_named_as_mind_calls():
    assert tool_name(dict(name='read_resource', args=dict(ServerName='mind', Uri='mind://foundation'))) == 'mind.resource'
    assert tool_name(dict(name='read_resource', args=dict(ServerName='probe', Uri='probe://x'))) == 'read_resource'
    assert tool_name(dict(name='call_mcp_tool', args=dict(ServerName='mind', ToolName='whoami'))) == 'mind.whoami'


@pytest.mark.asyncio
async def test_call_after_own_seal_says_sealed(server):
    register(server.store, 'test', dict(wake=1, conversation='only', client='fixture', transcript='transcript.jsonl'))
    server.observe(raw='working')
    server.seal([], 'learned', 'nothing')
    from mind_server.auth import conversation
    binding = conversation.set('only')
    try:
        answer = await server.call_tool('whoami', {})
    finally:
        conversation.reset(binding)
    assert answer['refused'] and answer['failed_check'] == 'wake_sealed'


def test_install_can_add_domains(config):
    """1 Jan 2027 (Audrie): the city and the Square are separate worlds; an install may
    name them as domains. whoami lists the allowed domains; a refusal names them."""
    config.extra_domains = ['city', 'square']
    config.ingest.keys['test'].can = ['wake']
    config.layers.L2 = config.layers.L3 = True
    server = MindServer(config)
    try:
        register(server.store, 'test', dict(wake=1, conversation='c', client='fixture', transcript='t.jsonl'))
        assert server.whoami()['domains'] == ['world', 'social', 'spatial', 'self', 'task', 'system', 'city', 'square']
        seen = server.observe(raw='a note about the Square', domain=['square', 'social'])
        assert 'id' in seen, seen
        from mind_server.store import Refused
        with pytest.raises(Refused, match='Allowed: world, social'):
            from mind_server.proposals import prepare
            prepare(server.store, 'percept', dict(domain=['harbour'], derived_from=[seen['id']],
                    provenance=dict(type='interpretation', source=dict(kind='self')), content=dict(reading='x')))
    finally:
        server.store.close()


def test_extra_domains_must_be_new_names(config_path):
    import json
    from mind_server.config import load_config
    data = json.loads(config_path.read_text())
    for bad in (['world'], ['City'], ['a', 'a']):
        data['extra_domains'] = bad
        config_path.write_text(json.dumps(data))
        with pytest.raises(Exception):
            load_config(config_path)
