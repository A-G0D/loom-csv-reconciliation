"""Local-only, single-user workbench."""
import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import catalog
from profile_csv import require, sha
from reconcile import canonical, fetch, inspect, pin
from workflow import ROOT, FORMAT, bundle, materialize, record, replay, seed


def view(relation):
    return dict(audit=relation['audit'], types=list(relation['types'].items()),
                preview=relation['rows'][:10], pairs=relation['pairs'][:10],
                exceptions=relation['exceptions'][:20])


def display(result):
    # JS Number cannot represent all exact signed 64-bit aggregates.
    out = {k: v for k, v in result.items() if k != 'selected'}
    for name in ('data', 'reference'):
        out[name] = [[None if v is None else str(v) for v in row] for row in out[name]]
    return out


class Workbench:
    def __init__(self, db):
        self.db = db
        self.active = None
        catalog.init(db)
        seed(db)

    def relation(self, spec):
        token = sha(canonical(spec))
        if self.active is None or self.active[0] != token:
            raws = [fetch(self.db, r) for r in spec['refs']]
            self.active = token, materialize(raws, spec)
        return self.active[1]

    def api(self, route, body):
        db = self.db
        if route == '/catalog':
            page = catalog.search(db, body.get('q', ''), body.get('offset', 0), 50)
            runs = [dict(digest=d, recipe=json.loads(r)) for d, r in db.execute(
                'SELECT digest,recipe FROM run ORDER BY rowid DESC LIMIT 25')]
            return dict(**page, runs=runs)
        if route == '/import':
            return catalog.add(db, body['csv'], title=body.get('title'),
                               dataset=body.get('id'), base=body.get('base'))
        if route == '/version':
            d = catalog.detail(db, body['id'], body.get('rev'))
            d['ref'] = pin(db, body['id'], d['selected'])
            return d
        if route == '/source':
            return 'source.csv', fetch(db, body['ref'])
        if route == '/audit':
            require(len(body['refs']) == 2, 'Choose two tables.')
            return inspect([fetch(db, ref) for ref in body['refs']], body['join'])[0]
        if route in ('/join', '/query'):
            require(len(body['spec']['refs']) == 2, 'Choose two tables.')
            relation = self.relation(body['spec'])
            if route == '/join':
                return view(relation)
            recipe = dict(format=FORMAT, spec=body['spec'], query=body['query'], budget=body['budget'])
            digest, result = record(db, relation, recipe)
            return dict(digest=digest, result=display(result))
        if route in ('/replay', '/export'):
            digest = body['digest']
            recipe, relation, result, files = replay(db, digest)
            if route == '/export':
                return 'loom-' + digest[:12] + '.zip', bundle(files)
            return dict(recipe=recipe, relation=view(relation), digest=digest, result=display(result))
        raise ValueError('Unknown request.')


ASSETS = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'),
          '/style.css': ('style.css', 'text/css')}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def allowed(self, write=False):
        host = '127.0.0.1:' + str(self.server.server_port)
        return self.headers.get('Host') == host and (not write or (
            self.headers.get('Origin') == 'http://' + host
            and self.headers.get('X-Loom') == '1'
            and self.headers.get_content_type() == 'application/json'))

    def send(self, data, mime='application/json', code=200, filename=None):
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path not in ASSETS:
            return self.send_error(404)
        file, mime = ASSETS[path]
        self.send((ROOT/'web'/file).read_bytes(), mime+'; charset=utf-8')

    def do_POST(self):
        if not self.allowed(True):
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length', '-1'))
            require(0 <= size <= 26*1024**2, 'Request too large.')
            body = json.loads(self.rfile.read(size))
            require(type(body) is dict)
            out = self.server.workbench.api(self.path, body)
            if isinstance(out, tuple):
                name, data = out
                return self.send(data, 'application/octet-stream', filename=name)
            self.send(canonical(out))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError) as e:
            msg = str(e) if isinstance(e, ValueError) else 'Invalid request.'
            self.send(canonical(dict(error=msg)), code=400)
        except sqlite3.Error:
            self.send(canonical(dict(error='Catalog unavailable. Check local storage.')), code=503)


def server(db, port):
    httpd = HTTPServer(('127.0.0.1', port), Handler)
    httpd.workbench = Workbench(db)
    return httpd


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--db', type=Path, default=Path('loom.sqlite'))
    opts = parser.parse_args()
    with server(catalog.connect(opts.db), opts.port) as httpd:
        print(f'http://127.0.0.1:{httpd.server_port}/', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
