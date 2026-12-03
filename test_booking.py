import uuid
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from app.core import SessionLocal
from .conftest import make_user, new_client

def mk_event(client, h, cap):
    r = client.post("/api/events", json={"name": "Gig", "capacity": cap}, headers=h)
    assert r.status_code == 201
    return r.json()["id"]

def counts(eid):
    with SessionLocal() as db:
        held = db.scalar(text("select coalesce(sum(seats),0) from holds where event_id=:e and status='active' and expires_at>clock_timestamp()"), {"e": eid})
        booked = db.scalar(text("select coalesce(sum(seats),0) from bookings where event_id=:e and status='confirmed'"), {"e": eid})
    return int(held), int(booked)

def test_g1_no_oversell_under_concurrency(client):
    _, org = make_user(0)
    cap = 20
    eid = mk_event(client, org, cap)
    users = [make_user(i)[1] for i in range(1, 81)]

    def go(i):
        r = new_client().post(f"/api/events/{eid}/holds", json={"seats": 1 + i % 3}, headers=users[i])
        return r.status_code, r.json()

    with ThreadPoolExecutor(40) as ex:
        res = list(ex.map(go, range(80)))
    assert {c for c, _ in res} <= {201, 409}
    granted = sum(b["seats"] for c, b in res if c == 201)
    held, booked = counts(eid)
    assert granted == held <= cap
    assert client.get(f"/api/events/{eid}", headers=org).json()["available"] == cap - held - booked

def test_last_seat_only_one_wins(client):
    _, org = make_user(0)
    eid = mk_event(client, org, 1)
    users = [make_user(i)[1] for i in range(1, 31)]
    with ThreadPoolExecutor(30) as ex:
        codes = list(ex.map(lambda h: new_client().post(f"/api/events/{eid}/holds", json={"seats": 1}, headers=h).status_code, users))
    assert codes.count(201) == 1 and codes.count(409) == 29

def test_g2_expired_hold_releases_seats(client):
    _, h = make_user(1)
    eid = mk_event(client, h, 2)
    hid = client.post(f"/api/events/{eid}/holds", json={"seats": 2}, headers=h).json()["id"]
    assert client.get(f"/api/events/{eid}", headers=h).json()["available"] == 0
    with SessionLocal.begin() as db:
        db.execute(text("update holds set expires_at = now() - interval '1 second' where id=:i"), {"i": hid})
    assert client.get(f"/api/events/{eid}", headers=h).json()["available"] == 2   # lazy expiry
    assert client.post(f"/api/events/{eid}/holds", json={"seats": 2}, headers=h).status_code == 201
    assert client.post(f"/api/holds/{hid}/confirm", headers={**h, "Idempotency-Key": "k-expired-1"}).status_code == 410

def test_g3_confirm_idempotent_even_concurrently(client):
    _, h = make_user(1)
    eid = mk_event(client, h, 5)
    hid = client.post(f"/api/events/{eid}/holds", json={"seats": 2}, headers=h).json()["id"]
    hh = {**h, "Idempotency-Key": str(uuid.uuid4())}
    with ThreadPoolExecutor(10) as ex:
        res = list(ex.map(lambda _: new_client().post(f"/api/holds/{hid}/confirm", headers=hh), range(10)))
    assert all(r.status_code == 200 for r in res)
    assert len({r.json()["id"] for r in res}) == 1
    with SessionLocal() as db:
        assert db.scalar(text("select count(*) from bookings")) == 1
    assert counts(eid) == (0, 2)

def test_g4_owner_only(client):
    _, a = make_user(1); _, b = make_user(2)
    eid = mk_event(client, a, 5)
    hid = client.post(f"/api/events/{eid}/holds", json={"seats": 1}, headers=a).json()["id"]
    assert client.post(f"/api/holds/{hid}/confirm", headers={**b, "Idempotency-Key": "key-for-b-123"}).status_code == 403
    assert client.delete(f"/api/holds/{hid}", headers=b).status_code == 403
    bid = client.post(f"/api/holds/{hid}/confirm", headers={**a, "Idempotency-Key": "key-for-a-123"}).json()["id"]
    assert client.delete(f"/api/bookings/{bid}", headers=b).status_code == 403
    assert client.get("/api/me/bookings", headers=b).json() == {"holds": [], "bookings": []}
    assert client.get("/api/events").status_code == 401

def test_g5_cancel_returns_seats_and_books_reconcile(client):
    _, h = make_user(1)
    eid = mk_event(client, h, 10)
    h1 = client.post(f"/api/events/{eid}/holds", json={"seats": 3}, headers=h).json()["id"]
    h2 = client.post(f"/api/events/{eid}/holds", json={"seats": 4}, headers=h).json()["id"]
    bid = client.post(f"/api/holds/{h1}/confirm", headers={**h, "Idempotency-Key": "reconcile-key-1"}).json()["id"]
    ev = client.get(f"/api/events/{eid}", headers=h).json()
    assert (ev["confirmed_bookings"], ev["active_holds"], ev["available"]) == (3, 4, 3)
    client.delete(f"/api/holds/{h2}", headers=h); client.delete(f"/api/bookings/{bid}", headers=h)
    assert client.get(f"/api/events/{eid}", headers=h).json()["available"] == 10
