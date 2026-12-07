import hashlib
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).resolve().parent / "static"

WEB_SECURITY_HEADERS = {
    "Content-Security-Policy": "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' blob:",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "frame-ancestors 'none'",
            "form-action 'self'",
            "require-trusted-types-for 'script'",
        ]
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-cache",
}

router = APIRouter(include_in_schema=False)


def _asset_hash(filename: str) -> str:
    digest = hashlib.sha256((STATIC_DIR / filename).read_bytes()).hexdigest()
    return digest[:10]


def _render_index_html() -> str:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css_v = _asset_hash("styles.css")
    js_v = _asset_hash("app.js")
    svg_v = _asset_hash("favicon.svg")
    ico_v = _asset_hash("favicon.ico")
    apple_v = _asset_hash("apple-touch-icon.png")
    return (
        html.replace(
            'href="/static/styles.css"',
            f'href="/static/styles.css?v={css_v}"',
        )
        .replace(
            'src="/static/app.js"',
            f'src="/static/app.js?v={js_v}"',
        )
        .replace(
            'href="/static/favicon.svg"',
            f'href="/static/favicon.svg?v={svg_v}"',
        )
        .replace(
            'href="/favicon.ico"',
            f'href="/favicon.ico?v={ico_v}"',
        )
        .replace(
            'href="/static/apple-touch-icon.png"',
            f'href="/static/apple-touch-icon.png?v={apple_v}"',
        )
    )


class HardenedStaticFiles(StaticFiles):
    """StaticFiles mount that attaches safe security headers to asset responses."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("Cache-Control", "no-cache")
        return response


@router.get("/")
def index_page() -> HTMLResponse:
    """Serve the Workout Tracker Upload & Extract web page with cache-busted asset URLs."""
    return HTMLResponse(
        content=_render_index_html(),
        headers=WEB_SECURITY_HEADERS,
    )


@router.get("/favicon.ico")
def favicon_ico() -> FileResponse:
    """Serve the root ICO favicon fallback with hardened headers."""
    return FileResponse(
        path=STATIC_DIR / "favicon.ico",
        media_type="image/x-icon",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "no-cache",
        },
    )
