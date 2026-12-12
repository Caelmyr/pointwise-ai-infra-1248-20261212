"""Run receiver and playback commands from a terminal."""
import argparse
import json
from pathlib import Path
import sys

from .console import COMMANDS, GENERAL, dispatch, initialize
from .demonstration import bench, demo, fuzz
from .endpoint import serve
from .store import RelayError, open_db


def within(maximum):
    def bound(raw):
        value = int(raw)
        if not 1 <= value <= maximum:
            raise argparse.ArgumentTypeError(f'expected an integer from 1 to {maximum}')
        return value
    return bound


def command_parser():
    parser = argparse.ArgumentParser(description='OrbitRelay telemetry pass and renderer exchange')
    parser.add_argument('--db', default=':memory:')
    tree = parser.add_subparsers(dest='command', required=True)
    for name in sorted(COMMANDS | GENERAL):
        tree.add_parser(name).add_argument('input', nargs='?', default='-', help='JSON path or - for stdin')
    tree.add_parser('demo').add_argument('--with-copy', action='store_true')
    metrics = tree.add_parser('bench')
    metrics.add_argument('--frames', type=within(200000), default=2000)
    metrics.add_argument('--rounds', type=within(20), default=3)
    partitions = tree.add_parser('fuzz')
    partitions.add_argument('--seed', type=int, default=174)
    partitions.add_argument('--rounds', type=within(10000), default=40)
    listener = tree.add_parser('serve')
    listener.add_argument('--host', default='127.0.0.1')
    listener.add_argument('--port', type=within(65535), default=24840)
    return parser


def main(argv=None):
    parser = command_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == 'serve':
            if args.db == ':memory:':
                parser.error('serve requires a file-backed database')
            with serve(args.db, args.host, args.port) as httpd:
                try:
                    httpd.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0
        if args.command == 'demo':
            result = demo(args.db, with_copy=args.with_copy)
        elif args.command == 'bench':
            result = bench(args.frames, args.rounds)
        elif args.command == 'fuzz':
            result = fuzz(args.seed, args.rounds)
        else:
            raw = sys.stdin.read() if args.input == '-' else Path(args.input).read_text(encoding='utf-8')
            with open_db(args.db) as database:
                initialize(database)
                result = dispatch(database, args.command, json.loads(raw))
    except (RelayError, OSError, ValueError) as error:
        print(json.dumps({'error': str(error), 'status': getattr(error, 'status', 400)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
