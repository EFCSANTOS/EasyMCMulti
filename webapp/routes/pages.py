"""Dashboard pages, login/session routes, static assets and health."""
from __future__ import annotations

import os
from typing import Any

from fastapi import HTTPException, Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from webapp import common
from webapp.services import Services, require_user
from webapp.auth import SESSION_COOKIE, SESSION_TTL_SEC, User, check_login, is_https
from webapp.pages.layout import SCRIPTS, STATIC_DIR, _render_dashboard_page

_WEBAPP_DIR = os.path.dirname(os.path.dirname(__file__))
APP_ICONS = {"icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png"}


def register(app: FastAPI, s: Services) -> None:

    @app.get("/")
    def root() -> HTMLResponse:
        return _render_dashboard_page("overview")

    @app.get("/login")
    def login() -> HTMLResponse:
        template_path = os.path.join(_WEBAPP_DIR, "templates", "login.html")
        with open(template_path, "r", encoding="utf-8") as handle:
            return HTMLResponse(handle.read())

    @app.post("/api/login")
    def api_login(payload: dict[str, Any], request: Request, response: Response) -> dict[str, Any]:
        username = str(payload.get("username") or "").strip()
        password = str(payload.get("password") or "")
        role = check_login(request, app.state.login_limiter, username, password, app.state.on_lockout)
        token = app.state.sessions.create(username, role)
        response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL_SEC, httponly=True, samesite="strict",
                            secure=is_https(request), path="/")
        return {"username": username, "role": role}

    @app.post("/api/logout")
    def api_logout(request: Request, response: Response) -> dict[str, Any]:
        app.state.sessions.delete(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"message": "Signed out."}

    @app.get("/api/session")
    def api_session(user: User = Depends(require_user)) -> dict[str, Any]:
        """Who is signed in and what the dashboard should show them (FEAT-10)."""
        can_stop = user.is_owner or bool(common._effective_config().get("friends_can_stop"))
        return {"username": user, "role": user.role, "can_stop": can_stop}

    @app.get("/dashboard")
    def dashboard() -> RedirectResponse:
        return RedirectResponse("/dashboard/overview")

    @app.get("/dashboard/{section}")
    def dashboard_section(section: str) -> HTMLResponse:
        return _render_dashboard_page(section)

    # ---------- Installable app (FEAT-16): manifest + icons, public like the other shells ----------
    @app.get("/manifest.webmanifest")
    def web_manifest() -> JSONResponse:
        manifest = {
            "name": "EZ Game Servers", "short_name": "EZ Games", "id": "/dashboard/overview",
            "start_url": "/dashboard/overview", "scope": "/", "display": "standalone",
            "background_color": "#0d0e10", "theme_color": "#0d0e10",
            "description": "Start, watch and manage your Minecraft and BeamMP servers.",
            "icons": [
                {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }
        return JSONResponse(manifest, media_type="application/manifest+json")

    @app.get("/icons/{name}")
    def app_icon(name: str) -> FileResponse:
        if name not in APP_ICONS:
            raise HTTPException(status_code=404, detail="Not found.")
        return FileResponse(os.path.join(STATIC_DIR, "icons", name), media_type="image/png",
                            headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/dashboard.css")
    def dashboard_css() -> FileResponse:
        return FileResponse(os.path.join(STATIC_DIR, "css", "dashboard.css"))

    @app.get("/js/{name}")
    def dashboard_script(name: str) -> FileResponse:
        if name not in SCRIPTS:
            raise HTTPException(status_code=404, detail="Not found.")
        return FileResponse(os.path.join(STATIC_DIR, "js", name), media_type="text/javascript")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "ez-server-webapp"}
