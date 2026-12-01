"""The agent token: a header the AI-agent bridge sends. The session cookie is not accepted on these routes, and
this token is not accepted on the browser routes (spec 6.2)."""
import secrets

from fastapi import APIRouter, Depends, Request

from studio.api.security import BadOrigin, Unauthorized

AGENT_TOKEN_HEADER = "X-Studio-Agent-Token"


def require_agent(request: Request) -> None:
    # A browser always adds Origin to a cross-site request, whatever the method: agents never send one.
    if request.headers.get("origin") is not None:
        raise BadOrigin("Agent requests must not carry an Origin header")
    got = request.headers.get(AGENT_TOKEN_HEADER)
    if not got or not secrets.compare_digest(got.encode(), request.app.state.agent_key.encode()):
        raise Unauthorized("Missing or invalid agent token")


def agent_router(prefix: str) -> APIRouter:
    return APIRouter(prefix=prefix, dependencies=[Depends(require_agent)])
