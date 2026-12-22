"""
@file backend/app/api/callback_url.py
@description The address a sign-in page sends the browser back to (ADR-064,
ADR-046, ADR-086): the configured one, else this API's own, built from a
forwarded host only when it names a host the API serves. And where the
browser goes once the sign-in is over: back to the page that started it, or
in the desktop app a page that says to go back to the app's window.
"""

from __future__ import annotations

import html
import os
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.security import is_host_allowed, is_origin_allowed

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def return_origin(request: Request, fallback: str) -> str:
    """Only allow sign-in redirects to a known frontend (ADR-064)."""
    origin = (request.headers.get("origin") or fallback or "").rstrip("/")
    if not origin.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="The page's origin is missing.")
    # After the sign-in the browser goes back only to one of our pages (ADR-064).
    if not is_origin_allowed(origin):
        raise HTTPException(status_code=403, detail="That page is not an origin of ÆHub (AEHUB_ALLOWED_ORIGINS).")
    return origin


def callback_url(request: Request, path: str, setting: str, service: str) -> str:
    """`setting` (an environment variable) when set, else this API's own address of `path`."""
    configured = (os.getenv(setting) or "").strip()
    if configured:
        return configured
    # ADR-064: forwarded headers are taken only when they name a host the
    # API serves (AEHUB_ALLOWED_HOSTS, like the Host check) and http(s).
    scheme = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if scheme not in ("http", "https"):
        scheme = request.url.scheme
    forwarded = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    host = (
        forwarded if forwarded and is_host_allowed(forwarded) else (request.headers.get("host") or request.url.netloc)
    )
    if not is_host_allowed(host):
        raise HTTPException(status_code=400, detail=f"Host not allowed for the {service} sign-in.")
    return f"{scheme}://{host}{path}"


def _page(service: str, first: str, second: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset='utf-8'><title>ÆHub · {html.escape(service)}</title>"
        "<body style='background:#030714;color:#dce6ff;font-family:system-ui;padding:40px'>"
        f"<p>{html.escape(first)}</p><p>{html.escape(second)}</p></body>",
        status_code=status,
    )


def sign_in_error(service: str, message: str) -> HTMLResponse:
    en, it = ("Settings", "IMPOSTAZIONI") if service == "ChatGPT" else (f"Tools → {service}", f"STRUMENTI → {service}")
    return _page(service, message, f"Go back to ÆHub → {en}. · Torna su ÆHub → {it}.", 400)


def sign_in_result(service: str, return_to: str, outcome: str) -> HTMLResponse | RedirectResponse:
    """Only 'refused' means sign-in failed. A connected account may lack plan usage."""
    separator = "&" if "?" in return_to else "?"
    return desktop_done(service, outcome != "refused") or RedirectResponse(
        f"{return_to}{separator}{service.lower()}={outcome}", status_code=303
    )


_DONE = {
    True: ("Done: ÆHub is connected.", "Fatto: ÆHub è collegato."),
    False: ("Nothing was connected.", "Non è stato collegato nulla."),
}


def desktop_done(service: str, connected: bool) -> Optional[HTMLResponse]:
    """
    The page that ends a sign-in in the desktop app, None elsewhere.

    The app's window shows only ÆHub (ADR-020), so the desktop opens sign-in
    pages in the system browser. That browser has no ÆHub session: sent back
    to the page that started the sign-in it would land on the login. It is
    told to go back to the window instead, which reads the state again when
    it gets the focus.
    """
    if os.getenv("ENVIRONMENT") != "desktop":
        return None
    english, italian = _DONE[connected]
    return _page(
        service,
        f"{service}: {english} You can close this page and go back to the ÆHub window.",
        f"{service}: {italian} Puoi chiudere questa pagina e tornare alla finestra di ÆHub.",
    )


__all__ = ["LOOPBACK_HOSTS", "return_origin", "callback_url", "desktop_done", "sign_in_error", "sign_in_result"]
