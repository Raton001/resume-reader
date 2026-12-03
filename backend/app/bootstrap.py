"""Create the first organization + super admin from environment variables (only when no users exist)."""

import logging
import re
import uuid

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password, validate_password_strength
from app.models import Organization, OrganizationMember, User
from app.models.enums import Role

log = logging.getLogger(__name__)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80] or "org"


def create_org_with_admin(db: Session, *, org_name: str, email: str, password: str, full_name: str = "Administrator",
                          role: Role = Role.SUPER_ADMIN) -> tuple[Organization, User]:
    if err := validate_password_strength(password):
        raise ValueError(err)
    try:  # same rules as the login endpoint, so the account can actually sign in
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid admin email: {exc}") from exc
    slug = slugify(org_name)
    if db.scalar(select(Organization).where(Organization.slug == slug)):
        slug = f"{slug}-{uuid.uuid4().hex[:6]}"
    org = Organization(id=uuid.uuid4(), name=org_name, slug=slug, default_phone_region=settings.DEFAULT_PHONE_REGION)
    user = User(id=uuid.uuid4(), email=email.lower(), full_name=full_name, password_hash=hash_password(password))
    db.add_all([org, user])
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    db.commit()
    return org, user


def bootstrap_admin(db: Session) -> None:
    if not settings.INITIAL_ADMIN_EMAIL or not settings.INITIAL_ADMIN_PASSWORD:
        return
    # Several API workers start at once: serialize bootstrap with a transaction-scoped advisory lock.
    db.execute(text("SELECT pg_advisory_xact_lock(814220001)"))
    if db.scalar(select(func.count()).select_from(User)):
        db.rollback()
        return
    try:
        create_org_with_admin(db, org_name=settings.INITIAL_ORG_NAME, email=settings.INITIAL_ADMIN_EMAIL,
                              password=settings.INITIAL_ADMIN_PASSWORD)
        log.info("Bootstrapped super admin %s", settings.INITIAL_ADMIN_EMAIL)
    except ValueError as exc:
        db.rollback()
        log.error("Initial admin not created: %s", exc)
