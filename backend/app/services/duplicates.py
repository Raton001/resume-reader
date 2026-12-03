"""Duplicate candidate detection (normalized email / E.164 phone) and user-driven merging.

Records are never deleted automatically: detection only creates review items. Merging is an explicit
user action; merged records are soft-deleted with ``merged_into_id`` and their source resume links are
moved to the surviving record so no resume reference is lost.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from app.models import Candidate, CandidateSourceFile, DuplicateCandidate
from app.models.enums import DuplicateStatus


def _active(model=Candidate):
    return and_(model.deleted_at.is_(None), model.merged_into_id.is_(None))


def _reasons(a: Candidate, b: Candidate) -> list[str]:
    reasons = []
    if a.email_normalized and a.email_normalized == b.email_normalized:
        reasons.append("email")
    if a.phone_e164 and a.phone_e164 == b.phone_e164:
        reasons.append("phone")
    return reasons


def _ordered(a: Candidate, b: Candidate) -> tuple[Candidate, Candidate]:
    """Return (newer, older): the newer record is flagged as a duplicate of the older one."""
    return (a, b) if (a.created_at, str(a.id)) > (b.created_at, str(b.id)) else (b, a)


def _upsert_pair(db: Session, org_id: uuid.UUID, newer: Candidate, older: Candidate, reasons: list[str]) -> bool:
    stmt = (
        insert(DuplicateCandidate)
        .values(
            id=uuid.uuid4(),
            organization_id=org_id,
            candidate_id=newer.id,
            duplicate_of_id=older.id,
            match_reasons=reasons,
            status=DuplicateStatus.PENDING,
        )
        .on_conflict_do_nothing(index_elements=["candidate_id", "duplicate_of_id"])
        .returning(DuplicateCandidate.id)
    )
    return db.execute(stmt).scalar_one_or_none() is not None


def detect_for_candidate(db: Session, cand: Candidate) -> int:
    conds = []
    if cand.email_normalized:
        conds.append(Candidate.email_normalized == cand.email_normalized)
    if cand.phone_e164:
        conds.append(Candidate.phone_e164 == cand.phone_e164)
    if not conds:
        return 0
    others = db.scalars(
        select(Candidate).where(
            Candidate.organization_id == cand.organization_id,
            Candidate.id != cand.id,
            _active(),
            or_(*conds),
        )
    ).all()
    created = 0
    for other in others:
        reasons = _reasons(cand, other)
        if reasons:
            newer, older = _ordered(cand, other)
            created += _upsert_pair(db, cand.organization_id, newer, older, reasons)
    return created


def detect_all(db: Session, org_id: uuid.UUID) -> int:
    a, b = aliased(Candidate), aliased(Candidate)
    rows = db.execute(
        select(a, b).join(
            b,
            and_(
                a.organization_id == b.organization_id,
                tuple_(a.created_at, a.id) > tuple_(b.created_at, b.id),
                or_(
                    and_(a.email_normalized.is_not(None), a.email_normalized == b.email_normalized),
                    and_(a.phone_e164.is_not(None), a.phone_e164 == b.phone_e164),
                ),
            ),
        ).where(a.organization_id == org_id, _active(a), _active(b))
    ).all()
    created = 0
    for newer, older in rows:
        created += _upsert_pair(db, org_id, newer, older, _reasons(newer, older))
    return created


def pending_duplicate_counts(db: Session, candidate_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not candidate_ids:
        return {}
    counts: dict[uuid.UUID, int] = {}
    rows = db.execute(
        select(DuplicateCandidate.candidate_id, DuplicateCandidate.duplicate_of_id).where(
            DuplicateCandidate.status == DuplicateStatus.PENDING,
            or_(DuplicateCandidate.candidate_id.in_(candidate_ids), DuplicateCandidate.duplicate_of_id.in_(candidate_ids)),
        )
    ).all()
    for c, d in rows:
        counts[c] = counts.get(c, 0) + 1
        counts[d] = counts.get(d, 0) + 1
    return counts


class MergeError(Exception):
    pass


def merge_candidates(
    db: Session,
    *,
    org_id: uuid.UUID,
    primary_id: uuid.UUID,
    secondary_ids: list[uuid.UUID],
    user_id: uuid.UUID,
    overrides: dict,
) -> Candidate:
    if primary_id in secondary_ids:
        raise MergeError("Primary candidate cannot also be a secondary")
    primary = db.scalar(select(Candidate).where(Candidate.id == primary_id, Candidate.organization_id == org_id, _active()))
    if not primary:
        raise MergeError("Primary candidate not found")
    secondaries = db.scalars(
        select(Candidate).where(Candidate.id.in_(secondary_ids), Candidate.organization_id == org_id, _active())
    ).all()
    if len(secondaries) != len(set(secondary_ids)):
        raise MergeError("One or more candidates to merge were not found")

    ts = datetime.now(UTC)
    for sec in secondaries:
        for attr in ("full_name", "email", "email_normalized", "phone", "phone_e164", "phone_country_code", "location"):
            if getattr(primary, attr) is None and getattr(sec, attr) is not None:
                setattr(primary, attr, getattr(sec, attr))
                fc_key = {"email_normalized": None, "phone_e164": None, "phone_country_code": None}.get(attr, attr)
                if fc_key and fc_key in (sec.field_confidence or {}):
                    primary.field_confidence = {**primary.field_confidence, fc_key: sec.field_confidence[fc_key]}
        # Preserve source resume references on the surviving record.
        db.execute(
            update(CandidateSourceFile)
            .where(CandidateSourceFile.candidate_id == sec.id)
            .values(candidate_id=primary.id, is_primary=False, merged_from_candidate_id=sec.id)
        )
        sec.merged_into_id = primary.id
        sec.deleted_at = ts
        sec.updated_by_id = user_id
        db.execute(
            update(DuplicateCandidate)
            .where(
                DuplicateCandidate.status == DuplicateStatus.PENDING,
                or_(DuplicateCandidate.candidate_id == sec.id, DuplicateCandidate.duplicate_of_id == sec.id),
            )
            .values(status=DuplicateStatus.MERGED, resolved_by_id=user_id, resolved_at=ts)
        )

    from app.services.candidates import apply_candidate_update  # local import to avoid a cycle

    if any(v is not None for v in overrides.values()):
        apply_candidate_update(db, primary, overrides, user_id=user_id)
    primary.updated_by_id = user_id
    db.flush()
    detect_for_candidate(db, primary)
    return primary
