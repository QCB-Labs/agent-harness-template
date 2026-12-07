"""Loopback MCP interface. Operator state is never exposed as a resource."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import validate, ValidationError
from mcp.server.fastmcp import FastMCP


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def append_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        stream.write((json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        stream.flush()
        os.fsync(stream.fileno())


class MindServer(FastMCP):
    def __init__(self, config):
        self.config = config
        self.audit_path = Path(config.paths.ledgers) / config.agent / 'audit.jsonl'
        super().__init__('mind-server', host=config.bind.host, port=config.bind.port)
        append_json(self.audit_path, {'at': utc_now(), 'startup': config.layers.model_dump()})
        self.tool()(self.whoami)

    def whoami(self) -> dict:
        return {'agent': self.config.agent, 'session': self.config.session.session,
                'wake': self.config.session.wake, 'clock': utc_now()}

    async def call_tool(self, name, arguments):
        tools = {tool.name: tool for tool in await self.list_tools()}
        if name not in tools:
            raise ValueError('unknown tool')
        schema = dict(tools[name].inputSchema, additionalProperties=False)
        validate(arguments, schema)
        result = self.whoami()
        append_json(self.audit_path, {'at': utc_now(), 'call': name, 'input': arguments,
                                     'output': result,
                                     'landed': [], 'refused': []})
        return result
