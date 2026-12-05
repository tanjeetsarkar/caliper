from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.contracts import SecurityContext
from app.core.errors import PolicyViolation
from app.gateway.auth import JWTAuthProvider

bearer = HTTPBearer(auto_error=False)
bearer_dependency = Depends(bearer)


async def authenticated_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = bearer_dependency,
) -> SecurityContext:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Bearer token required")
    try:
        auth: JWTAuthProvider = request.app.state.auth
        return auth.authenticate(credentials.credentials)
    except PolicyViolation as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


security_context_dependency = Depends(authenticated_context)


def require_scope(context: SecurityContext, scope: str) -> None:
    if scope not in context.scopes:
        raise HTTPException(status_code=403, detail=f"Missing required scope: {scope}")
