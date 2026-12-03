from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import (
    Challenge, ChallengeSet, Event, Membership, QuizAttempt, Role, SchoolClass, Solve, User,
    ValidationType, utcnow,
)


def mk_user(session, email="a@x.fr", **kw):
    u = User(email=email, name="A", **kw)
    session.add(u)
    session.flush()
    return u


def mk_challenge(session, cid="c1"):
    if session.get(ChallengeSet, "s1") is None:
        session.add(ChallengeSet(id="s1", path="s1", spec={}, content_hash="x"))
    c = Challenge(id=cid, set_id="s1", path=f"s1/{cid}", title={"fr": "t"}, validation_type=ValidationType.flag,
                  spec={}, content_hash="x")
    session.add(c)
    session.flush()
    return c


def test_user_defaults_and_unique_email(session):
    u = mk_user(session)
    assert u.role is Role.student and u.locale == "fr" and u.password_hash is None and u.is_active
    with pytest.raises(IntegrityError):
        mk_user(session)  # même e-mail


def test_invalid_enum_value_rejected(session, engine):
    from sqlalchemy import text
    with pytest.raises(IntegrityError):
        session.execute(text("INSERT INTO users (email, name, role, locale, is_active, created_at) "
                             "VALUES ('b@x.fr', 'B', 'admin', 'fr', 1, '2026-01-01')"))


def test_class_membership(session):
    u = mk_user(session)
    c = SchoolClass(name="BUT2 G1", join_code="ABC123")
    c.members.append(u)
    session.add(c)
    session.commit()
    assert [x.name for x in u.classes] == ["BUT2 G1"]
    session.delete(u)
    session.commit()
    assert session.scalars(select(Membership)).all() == []  # supprimé en cascade


def test_solve_unique_per_scope(session):
    u, ch = mk_user(session), mk_challenge(session)
    now = utcnow()
    ev = [Event(name=n, starts_at=now, ends_at=now + timedelta(hours=1)) for n in ("e1", "e2")]
    session.add_all(ev)
    session.flush()

    session.add(Solve(user_id=u.id, challenge_id=ch.id, points=5))
    session.flush()
    session.add(Solve(user_id=u.id, challenge_id=ch.id, event_id=ev[0].id, points=5))  # autre portée : permis
    session.add(Solve(user_id=u.id, challenge_id=ch.id, event_id=ev[1].id, points=5))
    session.flush()
    with pytest.raises(IntegrityError):  # doublon hors event
        session.add(Solve(user_id=u.id, challenge_id=ch.id, points=5))
        session.flush()
    session.rollback()


def test_solve_duplicate_in_event_rejected(session):
    u, ch = mk_user(session), mk_challenge(session)
    now = utcnow()
    ev = Event(name="e", starts_at=now, ends_at=now + timedelta(hours=1))
    session.add(ev)
    session.flush()
    session.add(Solve(user_id=u.id, challenge_id=ch.id, event_id=ev.id, points=1))
    session.flush()
    with pytest.raises(IntegrityError):
        session.add(Solve(user_id=u.id, challenge_id=ch.id, event_id=ev.id, points=1))
        session.flush()
    session.rollback()


def test_event_dates_check(session):
    now = utcnow()
    with pytest.raises(IntegrityError):
        session.add(Event(name="x", starts_at=now, ends_at=now - timedelta(hours=1)))
        session.flush()
    session.rollback()


def test_quiz_attempt_single_active_and_reset(session):
    u = mk_user(session)
    mk_challenge(session)
    session.commit()
    deadline = utcnow() + timedelta(minutes=4)

    def attempt():
        return QuizAttempt(user_id=u.id, set_id="s1", deadline_at=deadline)

    first = attempt()
    session.add(first)
    session.commit()
    with pytest.raises(IntegrityError):  # une seule tentative active
        session.add(attempt())
        session.flush()
    session.rollback()

    first.archived_at = utcnow()  # reset par un enseignant : l'ancienne est archivée
    session.commit()
    session.add(attempt())
    session.commit()
    assert len(session.scalars(select(QuizAttempt)).all()) == 2
