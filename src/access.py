"""One private workspace per API deployment. Authenticate before reading request bodies."""
from hmac import compare_digest

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from fastapi import HTTPException, Request

from src.config import get_settings
from src.models import OnBehalfOf


def effective_principal(request: Request, requested: OnBehalfOf | None) -> OnBehalfOf | None:
    if getattr(request.state, "principal", "owner") == "owner":
        return requested
    if requested is not None:
        raise HTTPException(403, "The analyst identity is assigned by the server.")
    return OnBehalfOf(tenant_id="workspace-analyst", region=request.state.region)


def owner_key() -> str:
    return get_settings().datapilot_owner_key.strip()


class WorkspaceAccess:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        if scope["method"] in {"GET", "HEAD"} and (
            path in {"/", "/index.html", "/health"} or path.startswith("/assets/")
        ):
            return await self.app(scope, receive, send)

        key = owner_key()
        headers = {"Cache-Control": "no-store"}
        if not key:
            response = JSONResponse({"detail": "Configure DATAPILOT_OWNER_KEY on the server."}, 503, headers)
        else:
            values = Headers(scope=scope).getlist("authorization")
            scheme, _, token = values[0].partition(" ") if len(values) == 1 else ("", "", "")
            settings = get_settings()
            analyst_key = settings.datapilot_analyst_key.strip()
            region = settings.datapilot_analyst_region.strip()
            bearer = scheme.lower() == "bearer" and bool(token)
            if analyst_key and compare_digest(analyst_key.encode(), key.encode()):
                response = JSONResponse({"detail": "Workspace keys must be distinct."}, 503, headers)
            elif bearer and compare_digest(token.encode(), key.encode()):
                scope.setdefault("state", {})["principal"] = "owner"
                return await self.app(scope, receive, send)
            elif bearer and analyst_key and compare_digest(token.encode(), analyst_key.encode()):
                from src.compiler.security import REGION_TO_COUNTRIES
                if (scope["method"] == "POST" and path in {"/ask", "/api/ask"}
                        and region in REGION_TO_COUNTRIES):
                    scope.setdefault("state", {}).update(principal="analyst", region=region)
                    return await self.app(scope, receive, send)
                response = JSONResponse({"detail": "Access denied."}, 403, headers)
            else:
                headers["WWW-Authenticate"] = "Bearer"
                response = JSONResponse({"detail": "Valid workspace key required."}, 401, headers)
        await response(scope, receive, send)
