"""Turn a bearer token into a SecurityContext.

Two token sources share one claim mapping:

* local demo tokens (HS256, signed by this server, ``ENV=local`` only), and
* OpenID Connect access/ID tokens validated against the issuer's JWKS.

Caliper's four application roles (viewer, analyst, steward, admin) are read
from the roles claim and turned into permissions *here*, on the server. Any
other role in the claim is a data role used by row-level security policies.
"""

import json
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jwt
from pydantic import ValidationError

from app.core.contracts import APP_ROLES, AppRole, SecurityContext
from app.core.errors import PolicyViolation

_VIEWER = frozenset(
    {"catalog:read", "query:execute", "dashboards:read", "charts:read", "mcp:connect"}
)
_ANALYST = _VIEWER | {
    "charts:write",
    "dashboards:write",
    "annotations:write",
    "drafts:write",
    "exports:csv",
}
_STEWARD = _ANALYST | {"versions:approve", "versions:activate"}
_ADMIN = _STEWARD | {"admin:read"}
ROLE_SCOPES: dict[AppRole, frozenset[str]] = {
    "viewer": _VIEWER,
    "analyst": _ANALYST,
    "steward": _STEWARD,
    "admin": _ADMIN,
}


@dataclass(frozen=True)
class ClaimMapping:
    tenant_claim: str = "tenant_id"
    default_tenant: str | None = None
    roles_claim: str = "roles"
    role_prefix: str = ""
    default_role: AppRole = "viewer"
    org_units_claim: str = "rls_attributes.allowed_org_units"
    name_claim: str = "name"


@dataclass(frozen=True)
class OIDCConfig:
    issuer: str
    audience: str | None


def _claim(claims: dict[str, Any], path: str) -> Any:
    value: Any = claims
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def app_role_for(roles: Iterable[str], mapping: ClaimMapping) -> AppRole:
    found = {
        role.removeprefix(mapping.role_prefix)
        for role in roles
        if role.startswith(mapping.role_prefix)
    }
    for role in reversed(APP_ROLES):
        if role in found:
            return role
    return mapping.default_role


class JWTAuthProvider:
    def __init__(
        self,
        secret: str,
        algorithm: str = "HS256",
        *,
        mapping: ClaimMapping | None = None,
        oidc: OIDCConfig | None = None,
        allow_local_tokens: bool = True,
    ) -> None:
        if not secret:
            raise ValueError("JWT signing secret must not be empty")
        self._secret = secret
        self._algorithm = algorithm
        self._mapping = mapping or ClaimMapping()
        self._oidc = oidc
        self._allow_local_tokens = allow_local_tokens
        self._jwks: jwt.PyJWKClient | None = None

    def authenticate(self, token: str) -> SecurityContext:
        claims = self._decode(token)
        mapping = self._mapping
        tenant_id = _claim(claims, mapping.tenant_claim) or mapping.default_tenant
        roles = _claim(claims, mapping.roles_claim)
        if roles is None:
            roles = []
        allowed = _claim(claims, mapping.org_units_claim) or []
        scopes = claims.get("scopes", [])
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise PolicyViolation("token is missing the tenant claim")
        if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
            raise PolicyViolation("token roles must be a list of strings")
        if not isinstance(allowed, list) or not all(isinstance(item, str) for item in allowed):
            raise PolicyViolation("allowed_org_units must be a list of strings")
        if not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes):
            raise PolicyViolation("token scopes must be a list of strings")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise PolicyViolation("token is missing required subject")
        app_role = app_role_for(roles, mapping)
        app_role_names = {f"{mapping.role_prefix}{role}" for role in APP_ROLES}
        data_roles = frozenset(role for role in roles if role not in app_role_names)
        name = _claim(claims, mapping.name_claim) or claims.get("preferred_username")
        try:
            expires_at = datetime.fromtimestamp(int(claims["exp"]), UTC)
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            raise PolicyViolation("token has an invalid expiration") from exc
        try:
            return SecurityContext(
                subject=subject,
                tenant_id=tenant_id,
                app_role=app_role,
                display_name=name if isinstance(name, str) else None,
                roles=data_roles,
                allowed_org_units=frozenset(allowed),
                scopes=ROLE_SCOPES[app_role] | frozenset(scopes),
                expires_at=expires_at,
            )
        except ValidationError as exc:
            raise PolicyViolation("invalid token security claims") from exc

    def _decode(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise PolicyViolation("invalid or expired bearer token") from exc
        try:
            if header.get("alg") == self._algorithm and self._allow_local_tokens:
                return jwt.decode(
                    token,
                    self._secret,
                    algorithms=[self._algorithm],
                    options={"require": ["sub", "exp", "iat"]},
                )
            if self._oidc is None:
                raise PolicyViolation("invalid or expired bearer token")
            signing_key = self._jwks_client().get_signing_key_from_jwt(token)
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"],
                issuer=self._oidc.issuer,
                audience=self._oidc.audience,
                options={
                    "require": ["sub", "exp", "iat", "iss"],
                    "verify_aud": self._oidc.audience is not None,
                },
            )
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as exc:
            raise PolicyViolation("invalid or expired bearer token") from exc

    def _jwks_client(self) -> jwt.PyJWKClient:
        if self._jwks is None:
            assert self._oidc is not None
            discovery = f"{self._oidc.issuer.rstrip('/')}/.well-known/openid-configuration"
            try:
                with urllib.request.urlopen(discovery, timeout=10) as response:  # noqa: S310
                    document = json.load(response)
            except (OSError, ValueError) as exc:
                raise PolicyViolation("cannot reach the identity provider") from exc
            jwks_uri = document.get("jwks_uri")
            if not isinstance(jwks_uri, str):
                raise PolicyViolation("identity provider discovery has no jwks_uri")
            self._jwks = jwt.PyJWKClient(jwks_uri, cache_keys=True, lifespan=3600)
        return self._jwks
