"""
tests/test_feed.py — Mixtape

Regression tests for the "Friends Listening Now" feed (Issue #2).
"""

import pytest
from datetime import datetime, timezone
from app import create_app, db
from models import User, Song, ListeningEvent, friendships
from services import feed_service


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


class FixedDatetime(datetime):
    """datetime whose now() is pinned to 2026-07-08 09:00 UTC (a Wednesday morning)."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 7, 8, 9, 0, 0, tzinfo=tz)


@pytest.fixture
def seed_feed(app, monkeypatch):
    """One viewer with two friends: one listened this morning, one last
    listened yesterday at 23:00 — less than 24 hours before 'now'."""
    monkeypatch.setattr(feed_service, "datetime", FixedDatetime)
    with app.app_context():
        viewer = User(username="nova", email="nova@example.com")
        friend_today = User(username="kenji", email="kenji@example.com")
        friend_yesterday = User(username="darius", email="darius@example.com")
        db.session.add_all([viewer, friend_today, friend_yesterday])
        db.session.flush()

        for friend in (friend_today, friend_yesterday):
            db.session.execute(
                friendships.insert().values(user_id=viewer.id, friend_id=friend.id)
            )
            db.session.execute(
                friendships.insert().values(user_id=friend.id, friend_id=viewer.id)
            )

        song = Song(title="Midnight Drive", artist="The Wanderers", shared_by=viewer.id)
        db.session.add(song)
        db.session.flush()

        db.session.add(ListeningEvent(
            user_id=friend_today.id, song_id=song.id,
            listened_at=datetime(2026, 7, 8, 8, 30, tzinfo=timezone.utc),
        ))
        db.session.add(ListeningEvent(
            user_id=friend_yesterday.id, song_id=song.id,
            listened_at=datetime(2026, 7, 7, 23, 0, tzinfo=timezone.utc),
        ))
        db.session.commit()
        yield {"viewer_id": viewer.id}


def test_feed_excludes_friends_who_last_listened_yesterday(app, seed_feed):
    """
    A friend whose last listen was yesterday evening must not appear this
    morning, even though that listen is less than 24 hours old.
    This is the Issue #2 regression: a rolling 24-hour window kept
    yesterday-evening listens in the feed until the same time the next day.
    """
    with app.app_context():
        feed = feed_service.get_friends_listening_now(seed_feed["viewer_id"])
        usernames = [item["friend"]["username"] for item in feed]
        assert "darius" not in usernames


def test_feed_includes_friends_who_listened_today(app, seed_feed):
    """Friends with a listen today (UTC) still appear in the feed."""
    with app.app_context():
        feed = feed_service.get_friends_listening_now(seed_feed["viewer_id"])
        usernames = [item["friend"]["username"] for item in feed]
        assert usernames == ["kenji"]
