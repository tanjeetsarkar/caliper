from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.contracts import APP_ROLES, SecurityContext
from app.core.errors import PolicyViolation
from app.gateway.auth import ROLE_SCOPES, JWTAuthProvider

bearer = HTTPBearer(auto_error=False)
bearer_dependency = Depends(bearer)


async def authenticated_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = bearer_dependency,
) -> SecurityContext:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Please sign in to continue")
    try:
        auth: JWTAuthProvider = request.app.state.auth
        return auth.authenticate(credentials.credentials)
    except PolicyViolation as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


security_context_dependency = Depends(authenticated_context)


def require_scope(context: SecurityContext, scope: str) -> None:
    if scope in context.scopes:
        return
    role = next((role for role in APP_ROLES if scope in ROLE_SCOPES[role]), None)
    message = (
        f"This needs the {role} role (you are signed in as {context.app_role})"
        if role
        else f"This needs the '{scope}' permission"
    )
    raise HTTPException(
        status_code=403, detail={"code": "forbidden", "message": message, "scope": scope}
    )
