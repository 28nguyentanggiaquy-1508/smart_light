"""Local same-origin smoke test; use only on loopback, not as production server."""
from pathlib import Path

from fastapi import Request
from fastapi.staticfiles import StaticFiles

from main import app

WEB_ROOT = Path(__file__).resolve().parent.parent / 'smart_light_app' / 'build' / 'web_public'
if not (WEB_ROOT / 'index.html').is_file():
    raise RuntimeError('Build smart_light_app/build/web_public before starting dev_web')


@app.middleware('http')
async def no_api_cache(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith('/api/') or request.url.path == '/':
        response.headers['Cache-Control'] = 'no-store'
    return response


# Register last: existing API and Swagger routes retain priority.
app.mount('/', StaticFiles(directory=WEB_ROOT, html=True), name='web')
