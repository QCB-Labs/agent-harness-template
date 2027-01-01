"""Brief 77 fix 4: a schema refusal names the argument, never the value.

Rehearsal 1: observe(text=...) was refused with "$: expected object", and the model
had to open the tool file to learn the argument is raw.
"""
import pytest
from mind_server.server import MindServer


@pytest.mark.asyncio
async def test_unknown_argument_is_named_with_the_ones_the_tool_takes(config):
    server = MindServer(config)
    try:
        result = await server.call_tool('observe', {'text': 'secret words in the value'})
        assert result['failed_check'] == 'schema'
        assert "'text'" in result['reason'] and 'raw' in result['reason']
        assert 'secret words' not in result['reason']
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_missing_required_argument_is_named(config):
    server = MindServer(config)
    try:
        result = await server.call_tool('recall', {})
        assert result['failed_check'] == 'schema'
        assert "missing required argument 'query'" in result['reason']
    finally:
        server.store.close()


@pytest.mark.asyncio
async def test_a_huge_wrong_value_still_gives_a_short_reason_without_it(config):
    server = MindServer(config)
    try:
        result = await server.call_tool('recall', {'query': ['x' * 100_000]})
        assert result['failed_check'] == 'schema'
        assert len(result['reason']) <= 300 and 'xxxx' not in result['reason']
    finally:
        server.store.close()
