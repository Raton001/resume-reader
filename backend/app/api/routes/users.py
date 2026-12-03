import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require_admin
from app.core.db import get_db
from app.core.security import hash_password, validate_password_strength
from app.models import OrganizationMember, User, UserSession
from app.models.enums import ROLE_RANK, Role
from app.schemas import MemberOut, Message, UserCreateIn, UserUpdateIn
from app.services.audit import audit

router = APIRouter(prefix="/users", tags=["users"])


def _can_manage(actor: AuthContext, target_role: Role) -> bool:
    """Admins manage recruiters/admins; only super admins can grant or manage super admin."""
    if actor.role == Role.SUPER_ADMIN:
        return True
    return ROLE_RANK[target_role] <= ROLE_RANK[Role.ADMIN] and actor.role == Role.ADMIN


def _member(db: Session, auth: AuthContext, user_id: uuid.UUID) -> tuple[User, OrganizationMember]:
    row = db.execute(
        select(User, OrganizationMember)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(User.id == user_id, OrganizationMember.organization_id == auth.org_id, User.deleted_at.is_(None))
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    return row[0], row[1]


def _out(user: User, member: OrganizationMember) -> MemberOut:
    return MemberOut(**{k: getattr(user, k) for k in ("id", "email", "full_name", "is_active", "last_login_at", "created_at")},
                     role=Role(member.role))


@router.get("", response_model=list[MemberOut])
def list_users(q: str | None = Query(None, max_length=200), auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = (
        select(User, OrganizationMember)
        .join(OrganizationMember, OrganizationMember.user_id == User.id)
        .where(OrganizationMember.organization_id == auth.org_id, User.deleted_at.is_(None))
        .order_by(User.created_at)
    )
    if q:
        term = f"%{q.replace('%', '').replace('_', '')}%"
        stmt = stmt.where((User.full_name.ilike(term)) | (User.email.ilike(term)))
    return [_out(u, m) for u, m in db.execute(stmt).all()]


@router.post("", response_model=MemberOut, status_code=201)
def create_user(body: UserCreateIn, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    if not _can_manage(auth, body.role):
        raise HTTPException(status_code=403, detail="You cannot create users with this role")
    if err := validate_password_strength(body.password):
        raise HTTPException(status_code=422, detail=err)
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    user = User(id=uuid.uuid4(), email=body.email.lower(), full_name=body.full_name.strip(),
                password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    member = OrganizationMember(organization_id=auth.org_id, user_id=user.id, role=body.role)
    db.add(member)
    audit(db, action="user.create", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="user", entity_id=user.id, details={"role": body.role})
    db.commit()
    return _out(user, member)


@router.patch("/{user_id}", response_model=MemberOut)
def update_user(user_id: uuid.UUID, body: UserUpdateIn, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user, member = _member(db, auth, user_id)
    if not _can_manage(auth, Role(member.role)) or (body.role and not _can_manage(auth, body.role)):
        raise HTTPException(status_code=403, detail="You cannot manage users with this role")
    if user.id == auth.user.id and (body.role or body.is_active is False):
        raise HTTPException(status_code=400, detail="You cannot change your own role or deactivate yourself")
    if body.role and member.role == Role.SUPER_ADMIN and body.role != Role.SUPER_ADMIN:
        _ensure_other_super_admin(db, auth, user.id)
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.role is not None:
        member.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(UTC)))
    audit(db, action="user.update", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="user", entity_id=user.id, details=body.model_dump(exclude_none=True, mode="json"))
    db.commit()
    return _out(user, member)


@router.delete("/{user_id}", response_model=Message)
def delete_user(user_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    user, member = _member(db, auth, user_id)
    if user.id == auth.user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    if not _can_manage(auth, Role(member.role)):
        raise HTTPException(status_code=403, detail="You cannot manage users with this role")
    if member.role == Role.SUPER_ADMIN:
        _ensure_other_super_admin(db, auth, user.id)
    now = datetime.now(UTC)
    user.is_active = False
    user.deleted_at = now
    user.email = f"deleted+{user.id.hex}@deleted.invalid"  # free the address, remove personal data
    user.full_name = "Deleted user"
    db.execute(update(UserSession).where(UserSession.user_id == user.id).values(revoked_at=now))
    audit(db, action="user.delete", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="user", entity_id=user.id)
    db.commit()
    return Message(detail="User deleted")


def _ensure_other_super_admin(db: Session, auth: AuthContext, user_id: uuid.UUID) -> None:
    others = db.scalar(
        select(func.count()).select_from(OrganizationMember).join(User, User.id == OrganizationMember.user_id).where(
            OrganizationMember.organization_id == auth.org_id, OrganizationMember.role == Role.SUPER_ADMIN,
            OrganizationMember.user_id != user_id, User.is_active.is_(True), User.deleted_at.is_(None),
        )
    )
    if not others:
        raise HTTPException(status_code=400, detail="The organization must keep at least one active super admin")
