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
