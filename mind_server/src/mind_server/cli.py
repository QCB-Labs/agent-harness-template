"""Operator entry point."""
import argparse
import json
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('command', nargs='?', choices=['status', 'pin-foundation', 'accept-findings'])
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.command in ('pin-foundation', 'accept-findings'):
        from pathlib import Path
        from .writer import WriterLock
        from .foundation import pin_foundation
        try:
            with WriterLock(Path(config.paths.ledgers) / config.agent):
                if args.command == 'pin-foundation':
                    output = pin_foundation(config)
                else:
                    from types import SimpleNamespace
                    from .wake import accept_findings
                    output = accept_findings(SimpleNamespace(config=config, root=(Path(config.paths.ledgers) / config.agent).resolve()))
                print(json.dumps(output))
        except (OSError, ValueError) as error:
            parser.error(str(error))
        return
    if args.command == 'status':
        from .store import Refused
        from types import SimpleNamespace
        from .wake_budget import read_budget
        try:
            budget = read_budget(SimpleNamespace(config=config))
        except Refused as error:
            budget = dict(refused=True, failed_check=error.check, reason=error.reason)
        print(json.dumps({'layers': config.layers.model_dump(), 'budget': budget}))
        return
    from .server import MindServer
    MindServer(config).run(transport='streamable-http')
