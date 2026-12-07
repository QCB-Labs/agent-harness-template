"""Operator entry point."""
import argparse
import json
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('command', nargs='?', choices=['status'])
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.command == 'status':
        print(json.dumps({'layers': config.layers.model_dump()}))
        return
    from .server import MindServer
    MindServer(config).run(transport='streamable-http')
