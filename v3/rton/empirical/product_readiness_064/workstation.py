"""064 workstation: the option-risk Match Center on top of the 063 factory.

    python -B -m uvicorn v3.rton.empirical.product_readiness_064.workstation:create_app --factory --host 127.0.0.1 --port 8000

Additive successor. The 063 factory (and through it 060) is built unchanged, then:
- ``/matches`` and ``/studio`` serve the 064 Match Center (option overlay at P3b moments);
  the 063 Match Center stays reachable at ``/matches/classic``;
- ``/`` redirects to ``/matches``; the landing page stays at ``/landing``;
- ``/rton-case`` keeps its content, with the main nav reduced to Match Center, Replay and
  Research case (in memory; the 063 file is not modified);
- read-only research documents at ``/research/status``, ``/research/p3b-review``,
  ``/research/p3b-experiment`` and ``/research/p4-product``;
- JSON under ``/api/p4/`` (see ``store.MatchStore``).
War Room, Coach, Analytics, Admin and Structure stay reachable by URL; they are only
removed from the main navigation.
"""
from __future__ import annotations

import html
from pathlib import Path
import re
from typing import Optional

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.routing import APIRoute

from v3.rton.empirical.product_readiness_063 import workstation as ws063

from .risk import RiskModel
from .store import MatchStore, NotBuilt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
UI = HERE / 'ui'
UI_FILES = {'match_center.js': 'text/javascript', 'option_overlay.js': 'text/javascript',
            'match_center.css': 'text/css'}
DOCS = {'status': ROOT / 'STATUS.md', 'p3b-review': ROOT / 'results' / 'p3b_review.md',
        'p3b-experiment': ROOT / 'results' / 'p3b_experiment.md',
        'p4-product': ROOT / 'results' / 'p4_product.md'}
DOC_LINKS = {'STATUS.md': '/research/status', 'p3b_review.md': '/research/p3b-review',
             'p3b_experiment.md': '/research/p3b-experiment', 'p4_product.md': '/research/p4-product'}
MATCH_ID = re.compile(r'^[A-Za-z0-9_-]{3,40}$')
NAV = ('<nav class="top-nav" aria-label="Workstation navigation">\n'
       '      <a class="nav-link" href="/matches">Match Center</a>\n'
       '      <a class="nav-link" href="/replay">Replay</a>\n'
       '      <a class="nav-link active" href="/rton-case" aria-current="page">Research case</a>\n'
       '    </nav>')
JSON_HEADERS = {'Cache-Control': 'no-store'}


def default_store() -> MatchStore:
    from v2.data.sources import data_dir
    base = data_dir() / 'cache'
    return MatchStore(base / 'p4', base / 'p3', RiskModel.load())


def simplified_case_page() -> bytes:
    page = (ws063.HERE / 'ui/case.html').read_text(encoding='utf-8')
    pattern = re.compile(r'<nav class="top-nav" aria-label="Workstation navigation">.*?</nav>', re.S)
    if len(pattern.findall(page)) != 1:
        raise RuntimeError('Review the changed 063 case page before simplifying its navigation')
    return pattern.sub(NAV, page, count=1).encode('utf-8')


def render_markdown(text: str) -> str:
    import markdown
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S).replace('<', '&lt;')
    body = markdown.markdown(text, extensions=['tables', 'fenced_code'])

    def link(m):
        href = html.unescape(m.group(1))
        if href.startswith(('http://', 'https://')):
            return f'<a href="{html.escape(href)}" rel="noopener noreferrer">'
        target = DOC_LINKS.get(href.split('#', 1)[0].rsplit('/', 1)[-1])
        return f'<a href="{target}">' if target else '<a>'
    return re.sub(r'<a href="([^"]*)">', link, body)


def doc_page(name: str) -> bytes:
    body = render_markdown(DOCS[name].read_text(encoding='utf-8-sig'))
    return (UI / 'research.html').read_text(encoding='utf-8').replace('{{BODY}}', body).encode('utf-8')


def create_app(store: Optional[MatchStore] = None):
    app = ws063.create_app()
    classic = next(r.endpoint for r in app.routes if isinstance(r, APIRoute) and r.path == '/matches')
    case_page = simplified_case_page()
    data = store or default_store()

    def match_center():
        return FileResponse(UI / 'match_center.html', headers={'Cache-Control': 'no-store'})

    def root():
        return RedirectResponse('/matches', status_code=307)

    def case():
        return HTMLResponse(case_page, headers={'Cache-Control': 'no-store'})

    replaced = {'/matches': match_center, '/studio': match_center, '/': root, '/rton-case': case}
    app.router.routes = [
        APIRoute(r.path, replaced[r.path], methods=['GET'], name=r.name)
        if isinstance(r, APIRoute) and r.path in replaced else r
        for r in app.routes
    ]

    def check(match_id: str) -> str:
        if not MATCH_ID.match(match_id) or not data.known(match_id):
            raise HTTPException(404, 'Unknown match.')
        return match_id

    def unavailable():
        return HTTPException(503, 'Moment data for this match has not been built. '
                                  'Run python -m v3.rton.empirical.product_readiness_064.build_moments')

    def catalog():
        return Response(data.catalog(), media_type='application/json', headers=JSON_HEADERS)

    def moments(match_id: str):
        check(match_id)
        try:
            body = data.moments(match_id)
        except NotBuilt:
            raise unavailable() from None
        return Response(body, media_type='application/json', headers=JSON_HEADERS)

    def after(match_id: str, n: int):
        check(match_id)
        try:
            return Response(_json(data.after(match_id, n)), media_type='application/json', headers=JSON_HEADERS)
        except NotBuilt:
            raise unavailable() from None
        except IndexError:
            raise HTTPException(404, 'Unknown moment.') from None

    def frames(match_id: str, period: int = Query(..., ge=1, le=9), chunk: int = Query(..., ge=0, le=100000)):
        check(match_id)
        try:
            body = data.frames(match_id, period, chunk)
        except NotBuilt:
            raise unavailable() from None
        except (KeyError, IndexError):
            raise HTTPException(404, 'No frames for this period and chunk.') from None
        return Response(body, media_type='application/json', headers=JSON_HEADERS)

    def ui_file(name: str):
        if name not in UI_FILES:
            raise HTTPException(404, 'Not found.')
        return FileResponse(UI / name, media_type=UI_FILES[name], headers={'Cache-Control': 'no-cache'})

    def research(name: str):
        if name not in DOCS:
            raise HTTPException(404, 'Not found.')
        return HTMLResponse(doc_page(name), headers={'Cache-Control': 'no-store'})

    app.add_api_route('/matches/classic', classic, methods=['GET'])
    app.add_api_route('/api/p4/matches', catalog, methods=['GET'])
    app.add_api_route('/api/p4/matches/{match_id}/moments', moments, methods=['GET'])
    app.add_api_route('/api/p4/matches/{match_id}/moments/{n}/after', after, methods=['GET'])
    app.add_api_route('/api/p4/matches/{match_id}/frames', frames, methods=['GET'])
    app.add_api_route('/p4/ui/{name}', ui_file, methods=['GET'])
    app.add_api_route('/research/{name}', research, methods=['GET'])
    app.state.p4_store = data
    return app


def _json(obj) -> bytes:
    import json
    return json.dumps(obj, separators=(',', ':'), allow_nan=False).encode('utf-8')
