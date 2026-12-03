import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, rate_limit
from app.core.config import settings
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.core.security import (
    DUMMY_HASH,
    create_access_token,
    csrf_token_for,
    generate_token,
    hash_password,
    hash_token,
    session_expiry,
    validate_password_strength,
    verify_password,
)
from app.models import Organization, OrganizationMember, PasswordResetToken, User, UserSession
from app.models.enums import Role
from app.schemas import (
    ChangePasswordIn,
    ForgotPasswordIn,
    LoginIn,
    MeOut,
    Message,
    OrganizationOut,
    ResetPasswordIn,
    UserOut,
)
from app.services.ai import ai_available
from app.services.audit import audit, client_ip
from app.services.mailer import send_email

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookies(response: Response, token: str, csrf: str, expires: datetime) -> None:
    max_age = int((expires - datetime.now(UTC)).total_seconds())
    common = dict(secure=settings.COOKIE_SECURE, samesite=settings.COOKIE_SAMESITE, max_age=max_age, path="/")
    response.set_cookie(settings.SESSION_COOKIE_NAME, token, httponly=True, **common)
    # Readable by the SPA so it can echo it in the X-CSRF-Token header (double-submit).
    response.set_cookie(settings.CSRF_COOKIE_NAME, csrf, httponly=False, **common)


def _me(db: Session, auth: AuthContext) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(auth.user),
        organization=OrganizationOut.model_validate(auth.organization),
        role=auth.role,
        csrf_token=csrf_token_for(str(auth.session_id)),
        ai_available=ai_available(),
    )


def _authenticate(db: Session, body: LoginIn, request: Request) -> tuple[User, OrganizationMember]:
    email = body.email.strip().lower()
    allowed, retry = limiter.hit(f"login-email:{email}", settings.RATE_LIMIT_LOGIN_PER_MINUTE)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many login attempts", headers={"Retry-After": str(retry)})
    user = db.scalar(select(User).where(func.lower(User.email) == email, User.deleted_at.is_(None)))
    if not user:
        verify_password(body.password, DUMMY_HASH)  # equalize timing
        audit(db, action="auth.login_failed", request=request, details={"reason": "unknown_user"})
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(body.password, user.password_hash):
        audit(db, action="auth.login_failed", request=request, user_id=user.id, details={"reason": "bad_password"})
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled")
    member = db.scalar(
        select(OrganizationMember)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(OrganizationMember.user_id == user.id, Organization.deleted_at.is_(None))
        .order_by(OrganizationMember.created_at)
    )
    if not member:
        raise HTTPException(status_code=403, detail="Account is not a member of any organization")
    return user, member


def _create_session(db: Session, user: User, member: OrganizationMember, request: Request, action: str) -> tuple[UserSession, str]:
    expires = session_expiry()
    sess = UserSession(
        id=uuid.uuid4(), user_id=user.id, organization_id=member.organization_id, expires_at=expires,
        ip_address=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:400],
    )
    db.add(sess)
    user.last_login_at = datetime.now(UTC)
    audit(db, action=action, request=request, user_id=user.id, organization_id=member.organization_id)
    db.commit()
    token = create_access_token(user_id=user.id, org_id=member.organization_id, session_id=sess.id, expires_at=expires)
    return sess, token


@router.post("/login", response_model=MeOut, dependencies=[Depends(rate_limit("login", settings.RATE_LIMIT_LOGIN_PER_MINUTE))])
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> MeOut:
    """Browser login: sets an httpOnly session cookie plus a CSRF cookie."""
    user, member = _authenticate(db, body, request)
    sess, token = _create_session(db, user, member, request, "auth.login")
    csrf = csrf_token_for(str(sess.id))
    _set_session_cookies(response, token, csrf, sess.expires_at)
    org = db.get(Organization, member.organization_id)
    return MeOut(
        user=UserOut.model_validate(user),
        organization=OrganizationOut.model_validate(org),
        role=Role(member.role),
        csrf_token=csrf,
        ai_available=ai_available(),
    )


@router.post("/token", dependencies=[Depends(rate_limit("login", settings.RATE_LIMIT_LOGIN_PER_MINUTE))])
def token(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """API-client login: returns a bearer token (use `Authorization: Bearer <token>`; no CSRF needed)."""
    user, member = _authenticate(db, body, request)
    sess, tok = _create_session(db, user, member, request, "auth.token_issued")
    return {"access_token": tok, "token_type": "bearer", "expires_at": sess.expires_at.isoformat()}


@router.post("/logout", response_model=Message)
def logout(request: Request, response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    db.execute(update(UserSession).where(UserSession.id == auth.session_id).values(revoked_at=datetime.now(UTC)))
    audit(db, action="auth.logout", request=request, user_id=auth.user.id, organization_id=auth.org_id)
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(settings.CSRF_COOKIE_NAME, path="/")
    return Message(detail="Logged out")


@router.post("/logout-all", response_model=Message)
def logout_all(request: Request, response: Response, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == auth.user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    audit(db, action="auth.logout_all", request=request, user_id=auth.user.id, organization_id=auth.org_id)
    db.commit()
    response.delete_cookie(settings.SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(settings.CSRF_COOKIE_NAME, path="/")
    return Message(detail="All sessions revoked")


@router.get("/me", response_model=MeOut)
def me(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MeOut:
    return _me(db, auth)


@router.post("/forgot-password", response_model=Message, dependencies=[Depends(rate_limit("forgot", 5))])
def forgot_password(body: ForgotPasswordIn, request: Request, db: Session = Depends(get_db)) -> Message:
    generic = Message(detail="If an account exists for that email, a reset link has been sent.")
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower(), User.deleted_at.is_(None)))
    if not user or not user.is_active:
        return generic
    token = generate_token()
    db.add(PasswordResetToken(
        user_id=user.id, token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.PASSWORD_RESET_TTL_MINUTES),
    ))
    audit(db, action="auth.password_reset_requested", request=request, user_id=user.id)
    db.commit()
    link = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={token}"
    send_email(
        user.email,
        f"{settings.APP_NAME} password reset",
        f"Hello {user.full_name},\n\nUse the link below to reset your password. It expires in "
        f"{settings.PASSWORD_RESET_TTL_MINUTES} minutes.\n\n{link}\n\nIf you did not request this, ignore this email.",
    )
    return generic


@router.post("/reset-password", response_model=Message, dependencies=[Depends(rate_limit("reset", 10))])
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)) -> Message:
    rec = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(body.token)))
    now = datetime.now(UTC)
    if not rec or rec.used_at is not None or rec.expires_at < now:
        raise HTTPException(status_code=400, detail="Reset link is invalid or has expired")
    if err := validate_password_strength(body.password):
        raise HTTPException(status_code=422, detail=err)
    user = db.get(User, rec.user_id)
    if not user:
        raise HTTPException(status_code=400, detail="Reset link is invalid or has expired")
    user.password_hash = hash_password(body.password)
    user.password_changed_at = now
    rec.used_at = now
    # Invalidate all existing sessions after a password reset.
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).values(revoked_at=now))
    audit(db, action="auth.password_reset", request=request, user_id=user.id)
    db.commit()
    return Message(detail="Password has been reset. You can now sign in.")


@router.post("/change-password", response_model=Message)
def change_password(body: ChangePasswordIn, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, auth.user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if err := validate_password_strength(body.new_password):
        raise HTTPException(status_code=422, detail=err)
    now = datetime.now(UTC)
    auth.user.password_hash = hash_password(body.new_password)
    auth.user.password_changed_at = now
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == auth.user.id, UserSession.id != auth.session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    audit(db, action="auth.password_changed", request=request, user_id=auth.user.id, organization_id=auth.org_id)
    db.commit()
    return Message(detail="Password changed; other sessions were signed out.")
