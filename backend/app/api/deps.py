import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.core.security import constant_time_equals, csrf_token_for, decode_access_token
from app.models import Organization, OrganizationMember, User, UserSession
from app.models.enums import ROLE_RANK, Role
from app.services.audit import client_ip

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class AuthContext:
    user: User
    organization: Organization
    role: Role
    session_id: uuid.UUID

    @property
    def org_id(self) -> uuid.UUID:
        return self.organization.id

    def has_role(self, minimum: Role) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[minimum]


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    token: str | None = None
    via_cookie = False
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    else:
        token = request.cookies.get(settings.SESSION_COOKIE_NAME)
        via_cookie = token is not None
    if not token:
        raise _unauthorized()

    payload = decode_access_token(token)
    if not payload:
        raise _unauthorized("Session expired or invalid")

    session_id = uuid.UUID(payload["jti"])
    # CSRF: cookie-authenticated, state-changing requests need the matching header (double submit).
    if via_cookie and request.method not in SAFE_METHODS:
        header = request.headers.get("x-csrf-token", "")
        if not header or not constant_time_equals(header, csrf_token_for(str(session_id))):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token missing or invalid")

    sess = db.get(UserSession, session_id)
    now = datetime.now(UTC)
    if not sess or sess.revoked_at is not None or sess.expires_at < now:
        raise _unauthorized("Session expired or revoked")

    user = db.get(User, uuid.UUID(payload["sub"]))
    if not user or not user.is_active or user.deleted_at is not None or user.id != sess.user_id:
        raise _unauthorized("Account disabled")

    member = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.organization_id == sess.organization_id,
        )
    )
    org = db.get(Organization, sess.organization_id)
    if not member or not org or org.deleted_at is not None:
        raise _unauthorized("No access to organization")

    allowed, retry = limiter.hit(f"api:{user.id}", settings.RATE_LIMIT_API_PER_MINUTE)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": str(retry)})

    request.state.user_id = user.id
    return AuthContext(user=user, organization=org, role=Role(member.role), session_id=session_id)


def require_role(minimum: Role):
    def _dep(auth: AuthContext = Depends(get_auth)) -> AuthContext:
        if not auth.has_role(minimum):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return auth

    return _dep


require_admin = require_role(Role.ADMIN)
require_super_admin = require_role(Role.SUPER_ADMIN)


def rate_limit(name: str, limit: int):
    def _dep(request: Request) -> None:
        allowed, retry = limiter.hit(f"{name}:{client_ip(request)}", limit)
        if not allowed:
            raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": str(retry)})

    return _dep
