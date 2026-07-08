"""
tests/test_notifications.py — Mixtape

Regression tests for rating notifications (Issue #4).
"""

import pytest
from app import create_app, db
from models import User, Song
from services.notification_service import rate_song, get_notifications


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def seed_users_and_song(app):
    """A sharer with one shared song, and a friend who will rate it."""
    with app.app_context():
        sharer = User(username="aaliya", email="aaliya@example.com")
        rater = User(username="kenji", email="kenji@example.com")
        db.session.add_all([sharer, rater])
        db.session.flush()

        song = Song(title="Golden Hour", artist="Solange K", shared_by=sharer.id)
        db.session.add(song)
        db.session.commit()
        yield {"sharer_id": sharer.id, "rater_id": rater.id, "song_id": song.id}


def test_rating_notifies_the_sharer(app, seed_users_and_song):
    """
    When a friend rates a shared song, the sharer must receive a
    notification — the Issue #4 regression (rating was saved but no
    notification was ever created).
    """
    with app.app_context():
        ids = seed_users_and_song
        rating = rate_song(ids["rater_id"], ids["song_id"], 5)
        assert rating.score == 5  # the rating itself is saved

        notifs = get_notifications(ids["sharer_id"])
        assert len(notifs) == 1
        assert notifs[0]["type"] == "song_rated"
        assert "kenji" in notifs[0]["body"]
        assert "Golden Hour" in notifs[0]["body"]


def test_rating_own_song_does_not_notify(app, seed_users_and_song):
    """Rating your own shared song must not create a self-notification,
    mirroring the guard in the playlist-add notification path."""
    with app.app_context():
        ids = seed_users_and_song
        rate_song(ids["sharer_id"], ids["song_id"], 4)
        assert get_notifications(ids["sharer_id"]) == []
