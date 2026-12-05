from datetime import UTC, datetime
from typing import Any

import jwt
from pydantic import ValidationError

from app.core.contracts import SecurityContext
from app.core.errors import PolicyViolation


class JWTAuthProvider:
    def __init__(self, secret: str, algorithm: str = "HS256") -> None:
        if not secret:
            raise ValueError("JWT signing secret must not be empty")
        self._secret = secret
        self._algorithm = algorithm

    def authenticate(self, token: str) -> SecurityContext:
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["sub", "exp", "iat"]},
            )
        except jwt.InvalidTokenError as exc:
            raise PolicyViolation("invalid or expired bearer token") from exc

        tenant_id = claims.get("tenant_id")
        roles = claims.get("roles")
        attributes = claims.get("rls_attributes")
        scopes = claims.get("scopes", [])
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise PolicyViolation("JWT is missing required tenant_id")
        if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
            raise PolicyViolation("JWT roles must be a list of strings")
        if not isinstance(attributes, dict):
            raise PolicyViolation("JWT is missing required rls_attributes")
        allowed = attributes.get("allowed_org_units", [])
        if not isinstance(allowed, list) or not all(isinstance(item, str) for item in allowed):
            raise PolicyViolation("allowed_org_units must be a list of strings")
        if not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
            raise PolicyViolation("JWT scopes must be a list of strings")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise PolicyViolation("JWT is missing required subject")
        try:
            expires_at = datetime.fromtimestamp(int(claims["exp"]), UTC)
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            raise PolicyViolation("JWT has an invalid expiration") from exc
        try:
            return SecurityContext(
                subject=subject,
                tenant_id=tenant_id,
                roles=frozenset(roles),
                allowed_org_units=frozenset(allowed),
                scopes=frozenset(scopes),
                expires_at=expires_at,
            )
        except ValidationError as exc:
            raise PolicyViolation("invalid JWT security claims") from exc
