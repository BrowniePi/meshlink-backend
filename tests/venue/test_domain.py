import json

import pytest

from venue import domain

from helpers import seed_user


def outbox_ops(db):
    return [(r[0], json.loads(r[1])) for r in
            db.execute("SELECT op, payload FROM outbox ORDER BY seq")]


def make_friends(db, a, b):
    domain.send_friend_request(db, a, b)
    domain.accept_friend_request(db, b, a)


def test_friend_request_flow_and_outbox(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    req = domain.send_friend_request(db, "alice", "bob")
    assert req["state"] == "pending"

    # Idempotent while pending: same created_at, no duplicate outbox op.
    again = domain.send_friend_request(db, "alice", "bob")
    assert again["created_at"] == req["created_at"]
    assert len([o for o, _ in outbox_ops(db) if o == "friend_request"]) == 1

    split = domain.get_friend_requests(db, "bob")
    assert split["incoming"] == [{"from_user": "alice",
                                  "created_at": req["created_at"]}]

    accepted = domain.accept_friend_request(db, "bob", "alice")
    assert accepted["friend"]["username"] == "alice"
    with pytest.raises(domain.VenueError) as exc:
        domain.send_friend_request(db, "alice", "bob")
    assert exc.value.status == 409  # already friends


def test_friend_request_errors(db):
    seed_user(db, "alice")
    with pytest.raises(domain.VenueError) as exc:
        domain.send_friend_request(db, "alice", "alice")
    assert exc.value.status == 400
    with pytest.raises(domain.VenueError) as exc:
        domain.send_friend_request(db, "alice", "ghost")
    assert exc.value.status == 404
    with pytest.raises(domain.VenueError) as exc:
        domain.accept_friend_request(db, "alice", "ghost")
    assert exc.value.status == 404


def test_accept_preserves_share_flags(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    # A revoked pair with flags set, re-friending.
    domain.mirror_friendship(db, "alice", "alice", "bob", "revoked", True, False)
    domain.send_friend_request(db, "alice", "bob")
    domain.accept_friend_request(db, "bob", "alice")
    row = domain.friendships_of(db, "alice")[0]
    assert row["state"] == "friends"
    assert row["a_shares_loc"] is True
    assert row["b_shares_loc"] is False


def test_messages_require_friendship_and_ack_scoping(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    with pytest.raises(domain.VenueError) as exc:
        domain.send_message(db, "alice", "bob", "deadbeef")
    assert exc.value.status == 403

    make_friends(db, "alice", "bob")
    msg = domain.send_message(db, "alice", "bob", "deadbeef")
    assert [m["id"] for m in domain.inbox(db, "bob")] == [msg["id"]]

    # Alice cannot ack Bob's inbox.
    assert domain.ack_messages(db, "alice", [msg["id"]]) == {"acked": 0}
    assert domain.ack_messages(db, "bob", [msg["id"]]) == {"acked": 1}
    assert domain.inbox(db, "bob") == []


def test_location_replace_all_and_coalesced_outbox(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    seed_user(db, "carol")
    domain.put_location_blobs(db, "alice", [
        {"friend_username": "bob", "ciphertext": "c1"},
        {"friend_username": "carol", "ciphertext": "c2"},
    ])
    # Second upload drops carol (revoke) and supersedes the queued op.
    domain.put_location_blobs(db, "alice", [
        {"friend_username": "bob", "ciphertext": "c3"},
    ])
    assert domain.get_location(db, "bob", "alice")["ciphertext"] == "c3"
    with pytest.raises(domain.VenueError) as exc:
        domain.get_location(db, "carol", "alice")
    assert exc.value.status == 404

    puts = [(o, p) for o, p in outbox_ops(db) if o == "put_location"]
    assert len(puts) == 1
    assert puts[0][1]["blobs"] == [{"friend_username": "bob", "ciphertext": "c3"}]


def test_get_location_uniform_404(db):
    seed_user(db, "alice")
    for owner in ("ghost", "alice"):
        with pytest.raises(domain.VenueError) as exc:
            domain.get_location(db, "alice", owner)
        assert exc.value.status == 404
        assert exc.value.message == "location not available"


def test_mirror_friendship_canonicalizes(db):
    seed_user(db, "alice")
    seed_user(db, "bob")
    row = domain.mirror_friendship(db, "bob", "bob", "alice", "friends",
                                   True, False)
    # bob > alice, so flags travel with their user when the pair is flipped.
    assert (row["user_a"], row["user_b"]) == ("alice", "bob")
    assert row["a_shares_loc"] is False
    assert row["b_shares_loc"] is True
    with pytest.raises(domain.VenueError) as exc:
        domain.mirror_friendship(db, "carol", "alice", "bob", "friends",
                                 False, False)
    assert exc.value.status == 403


def test_ticket_issue_and_lookup(db):
    ticket = {"ticket_id": "t1", "event_id": "ev", "buyer_pubkey": "cc" * 32,
              "issued_at": 1, "expires_at": 2}
    domain.create_ticket(db, ticket)
    assert domain.get_ticket(db, "t1") == ticket
    assert domain.get_ticket(db, "nope") is None
    assert outbox_ops(db)[-1] == ("ticket", ticket)
