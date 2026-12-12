"""Expose the relay dispatcher over local HTTP without external dependencies."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

from .console import COMMANDS, GENERAL, dispatch, initialize
from .store import RelayError, open_db

BODY_LIMIT = 600_000


def handler_for(path):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, obj):
            wire = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(wire)))
            self.end_headers()
            self.wfile.write(wire)

        def log_message(self, _format, *_args):
            pass

        def do_GET(self):
            if self.path == '/healthz':
                self.send_json(200, {'ready': True})
            elif self.path == '/routes':
                self.send_json(200, {'post': [f'/v1/{name}' for name in sorted(GENERAL | COMMANDS)]})
            else:
                self.send_json(404, {'error': 'unknown endpoint'})

        def do_POST(self):
            operation = self.path.removeprefix('/v1/')
            if not self.path.startswith('/v1/') or operation not in GENERAL | COMMANDS:
                self.send_json(404, {'error': 'unknown endpoint'})
                return
            try:
                count = int(self.headers.get('Content-Length', 0))
                if not 0 < count <= BODY_LIMIT:
                    raise RelayError('invalid HTTP body length', 413)
                payload = json.loads(self.rfile.read(count))
                with open_db(path) as database:
                    result = dispatch(database, operation, payload)
            except RelayError as error:
                self.send_json(error.status, {'error': str(error)})
            except (ValueError, UnicodeError):
                self.send_json(400, {'error': 'could not decode JSON'})
            else:
                self.send_json(200, result)

    return Handler


def serve(path, host, port):
    with open_db(path) as database:
        initialize(database)
    return ThreadingHTTPServer((host, port), handler_for(path))
