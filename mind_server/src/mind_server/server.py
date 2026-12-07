"""Loopback MCP interface. Operator state is never exposed as a resource."""
import json
from pathlib import Path

from jsonschema import validate, ValidationError
from mcp.server.fastmcp import FastMCP
from .server_io import utc_now
from .store import Store, Refused


class MindServer(FastMCP):
    def __init__(self, config):
        self.config = config
        self.store = Store(config)
        self.audit_path = Path(config.paths.ledgers) / config.agent / 'audit.jsonl'
        super().__init__('mind-server', host=config.bind.host, port=config.bind.port)
        self.store.audit({'at': utc_now(), 'startup': config.layers.model_dump()})
        self.tool()(self.whoami)

    def whoami(self) -> dict:
        return {'agent': self.config.agent, 'session': self.config.session.session,
                'wake': self.config.session.wake, 'clock': utc_now()}

    async def call_tool(self, name, arguments):
        tools = {tool.name: tool for tool in await self.list_tools()}
        landed, refused = [], []
        try:
            if name not in tools:
                raise Refused('unknown_tool', 'This tool is not available.')
            schema = dict(tools[name].inputSchema, additionalProperties=False)
            validate(arguments, schema)
            result = self.whoami()
        except ValidationError as error:
            result, identifier = self.store.refusal(name, Refused('schema', error.message))
            refused.append(identifier)
        except Refused as error:
            result, identifier = self.store.refusal(name, error)
            refused.append(identifier)
        self.store.audit({'at': utc_now(), 'call': name, 'input': arguments,
                          'output': result, 'landed': landed, 'refused': refused})
        return result
