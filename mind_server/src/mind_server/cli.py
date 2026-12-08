"""Operator entry point."""
import argparse
import json
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('command', nargs='?', choices=['status', 'pin-foundation'])
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.command == 'pin-foundation':
        from pathlib import Path
        from .writer import WriterLock
        from .foundation import pin_foundation
        try:
            with WriterLock(Path(config.paths.ledgers) / config.agent):
                print(json.dumps(pin_foundation(config)))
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
