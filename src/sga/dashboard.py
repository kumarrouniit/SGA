"""Same-origin browser interface; evidence is rendered as text, never HTML."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

router = APIRouter(include_in_schema=False)
STATIC = Path(__file__).parent / "web"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


@router.get("/")
def dashboard():
    return FileResponse(STATIC / "index.html", headers=HEADERS)


@router.get("/dashboard.js")
def javascript():
    return FileResponse(
        STATIC / "dashboard.js", media_type="text/javascript", headers=HEADERS
    )


@router.get("/dashboard.css")
def stylesheet():
    return FileResponse(
        STATIC / "dashboard.css", media_type="text/css", headers=HEADERS
    )
