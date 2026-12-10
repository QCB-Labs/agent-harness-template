"""Operator entry point."""
import argparse
import json
from .config import load_config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('command', nargs='?', choices=['check', 'gaps', 'status', 'backup', 'verify-backup', 'restore', 'probe-copy', 'pin-foundation', 'accept-findings', 'add-ingest-key', 'register-agent-key'])
    parser.add_argument('name', nargs='?')
    parser.add_argument('target', nargs='?')
    parser.add_argument('--replace', action='store_true')
    parser.add_argument('--since')
    parser.add_argument('--accept-findings', action='store_true')
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.command == 'register-agent-key':
        from pathlib import Path
        from .writer import WriterLock
        from .auth import register_key
        try:
            with WriterLock(Path(config.paths.ledgers) / config.agent):
                register_key(config, args.name, args.replace)
        except ValueError as error:
            parser.error(str(error))
        return
    if args.command == 'add-ingest-key':
        from pathlib import Path
        from .writer import WriterLock
        from .capture_http import add_key
        if not args.name:
            parser.error('add-ingest-key requires a name')
        with WriterLock(Path(config.paths.ledgers) / config.agent):
            print(add_key(config, args.name))
        return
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
    if args.command in ('check', 'gaps', 'status', 'backup', 'verify-backup', 'restore', 'probe-copy'):
        from pathlib import Path
        from .writer import WriterLock
        from . import offline
        try:
            with WriterLock(Path(config.paths.ledgers) / config.agent):
                code = 0
                if args.command == 'probe-copy':
                    if not args.name:
                        raise ValueError('probe-copy requires a target folder')
                    from .probes import probe_copy
                    output = probe_copy(config, args.config, args.name)
                elif args.command == 'check':
                    output = offline.scan(config)[0]
                    code = 0 if output['passed'] else 1
                elif args.command == 'gaps':
                    output = offline.gaps(config, args.since)
                elif args.command == 'status':
                    output = offline.status(config)
                    code = 2 if output['warning'] else 0
                else:
                    from . import backups
                    if args.command == 'backup':
                        output = backups.backup(config, args.config, args.name, args.accept_findings)
                    elif args.command == 'verify-backup':
                        if not args.name:
                            raise ValueError('verify-backup requires a folder')
                        output = backups.verify_backup(args.name, Path(config.paths.ledgers) / config.agent)
                        code = 0 if output['passed'] else 1
                    else:
                        if not args.name or not args.target:
                            raise ValueError('restore requires backup and target folders')
                        output = backups.restore(args.name, args.target, args.accept_findings, Path(config.paths.ledgers) / config.agent)
                print(json.dumps(output))
                return code
        except (OSError, ValueError) as error:
            parser.error(str(error))
    from .server import MindServer
    MindServer(config).run(transport='streamable-http')
