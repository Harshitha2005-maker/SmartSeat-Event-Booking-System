import asyncio, datetime as dt, logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.security import HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, update, func
from sqlalchemy.exc import IntegrityError
from .core import SessionLocal, HOLD_TTL, MAX_SEATS, SWEEP_EVERY, hash_pw, check_pw, make_token, read_token
from .models import User, Event, Hold, Booking

log = logging.getLogger("seatlock")
NOW = func.clock_timestamp  # real DB time, not transaction-start time

# ---------- availability (single source of truth for G1/G5) ----------
def _held(event_col):
    return (select(func.coalesce(func.sum(Hold.seats), 0))
            .where(Hold.event_id == event_col, Hold.status == "active", Hold.expires_at > NOW())
            .scalar_subquery())

def _booked(event_col):
    return (select(func.coalesce(func.sum(Booking.seats), 0))
            .where(Booking.event_id == event_col, Booking.status == "confirmed")
            .scalar_subquery())

def event_rows(db, event_id=None):
    q = select(Event, _held(Event.id), _booked(Event.id)).order_by(Event.id.desc())
    if event_id is not None:
        q = q.where(Event.id == event_id)
    return [{"id": e.id, "name": e.name, "capacity": e.capacity, "active_holds": int(h),
             "confirmed_bookings": int(b), "available": e.capacity - int(h) - int(b)}
            for e, h, b in db.execute(q).all()]

# ---------- sweeper (G2: lazy expiry in queries + background cleanup) ----------
def sweep_once():
    with SessionLocal.begin() as db:
        r = db.execute(update(Hold).where(Hold.status == "active", Hold.expires_at <= NOW())
                       .values(status="expired"))
        return r.rowcount

@asynccontextmanager
async def lifespan(app):
    async def loop():
        while True:
            await asyncio.sleep(SWEEP_EVERY)
            try:
                await asyncio.to_thread(sweep_once)
            except Exception:
                log.exception("sweeper failed")
    task = asyncio.create_task(loop())
    yield
    task.cancel()

app = FastAPI(title="SeatLock", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)

def current_user(creds=Depends(bearer)) -> User:
    if not creds:
        raise HTTPException(401, "Not signed in")
    try:
        uid = read_token(creds.credentials)
    except Exception:
        raise HTTPException(401, "Invalid or expired token")
    with SessionLocal() as db:
        u = db.get(User, uid)
    if not u:
        raise HTTPException(401, "Unknown user")
    return u

# ---------- schemas ----------
class SignupIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=72)

class LoginIn(BaseModel):
    email: str
    password: str

class EventIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    capacity: int = Field(ge=1, le=1_000_000)

class HoldIn(BaseModel):
    seats: int = Field(ge=1, le=MAX_SEATS)

def hold_out(h: Hold):
    now = dt.datetime.now(dt.timezone.utc)
    left = max(0, int((h.expires_at - now).total_seconds())) if h.status == "active" else 0
    status = "expired" if h.status == "active" and left == 0 else h.status
    return {"id": h.id, "event_id": h.event_id, "seats": h.seats, "status": status,
            "expires_at": h.expires_at.isoformat(), "seconds_left": left}

def booking_out(b: Booking):
    return {"id": b.id, "event_id": b.event_id, "hold_id": b.hold_id, "seats": b.seats,
            "status": b.status, "created_at": b.created_at.isoformat()}

# ---------- accounts ----------
@app.post("/api/signup", status_code=201)
def signup(body: SignupIn):
    try:
        with SessionLocal.begin() as db:
            u = User(email=body.email.lower(), name=body.name, password_hash=hash_pw(body.password))
            db.add(u); db.flush()
            return {"token": make_token(u.id), "name": u.name}
    except IntegrityError:
        raise HTTPException(409, "Email already registered")

@app.post("/api/login")
def login(body: LoginIn):
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == body.email.lower()))
    if not u or not check_pw(body.password, u.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(u.id), "name": u.name}

# ---------- events ----------
@app.post("/api/events", status_code=201)
def create_event(body: EventIn, user: User = Depends(current_user)):
    with SessionLocal.begin() as db:
        e = Event(name=body.name.strip(), capacity=body.capacity, created_by=user.id)
        db.add(e); db.flush()
        return event_rows(db, e.id)[0]

@app.get("/api/events")
def list_events(user: User = Depends(current_user)):
    with SessionLocal() as db:
        return {"hold_ttl_seconds": HOLD_TTL, "events": event_rows(db)}

@app.get("/api/events/{event_id}")
def get_event(event_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        rows = event_rows(db, event_id)
    if not rows:
        raise HTTPException(404, "Event not found")
    return rows[0]

# ---------- hold (G1) ----------
@app.post("/api/events/{event_id}/holds", status_code=201)
def place_hold(event_id: int, body: HoldIn, user: User = Depends(current_user)):
    with SessionLocal.begin() as db:
        # Row lock on the event serialises all seat claims for this event inside Postgres.
        ev = db.scalar(select(Event).where(Event.id == event_id).with_for_update())
        if not ev:
            raise HTTPException(404, "Event not found")
        used = db.scalar(select(_held(ev.id) + _booked(ev.id)))
        if body.seats > ev.capacity - int(used):
            raise HTTPException(409, f"Only {ev.capacity - int(used)} seat(s) left")
        h = Hold(event_id=ev.id, user_id=user.id, seats=body.seats,
                 expires_at=NOW() + dt.timedelta(seconds=HOLD_TTL))
        db.add(h); db.flush(); db.refresh(h)
        return hold_out(h)

# ---------- confirm (G3, G4) ----------
@app.post("/api/holds/{hold_id}/confirm")
def confirm(hold_id: int, idempotency_key: str = Header(min_length=8, max_length=100),
            user: User = Depends(current_user)):
    try:
        with SessionLocal.begin() as db:
            h = db.scalar(select(Hold).where(Hold.id == hold_id).with_for_update())
            if not h:
                raise HTTPException(404, "Hold not found")
            if h.user_id != user.id:
                raise HTTPException(403, "Not your hold")
            prior = db.scalar(select(Booking).where(Booking.user_id == user.id,
                                                    Booking.idempotency_key == idempotency_key))
            if prior:  # retry: return stored result
                if prior.hold_id != h.id:
                    raise HTTPException(422, "Idempotency key already used for a different hold")
                return booking_out(prior)
            if h.status != "active":
                raise HTTPException(409, f"Hold is {h.status}")
            if h.expires_at <= db.scalar(select(NOW())):
                raise HTTPException(410, "Hold expired")
            h.status = "confirmed"
            b = Booking(event_id=h.event_id, user_id=user.id, hold_id=h.id, seats=h.seats,
                        idempotency_key=idempotency_key)
            db.add(b); db.flush(); db.refresh(b)
            return booking_out(b)
    except IntegrityError:
        raise HTTPException(409, "Idempotency key conflict")

# ---------- cancel (G4) ----------
@app.delete("/api/holds/{hold_id}")
def cancel_hold(hold_id: int, user: User = Depends(current_user)):
    with SessionLocal.begin() as db:
        h = db.scalar(select(Hold).where(Hold.id == hold_id).with_for_update())
        if not h:
            raise HTTPException(404, "Hold not found")
        if h.user_id != user.id:
            raise HTTPException(403, "Not your hold")
        if h.status == "confirmed":
            raise HTTPException(409, "Hold already confirmed; cancel the booking instead")
        if h.status == "active":
            h.status = "cancelled"
        return hold_out(h)

@app.delete("/api/bookings/{booking_id}")
def cancel_booking(booking_id: int, user: User = Depends(current_user)):
    with SessionLocal.begin() as db:
        b = db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
        if not b:
            raise HTTPException(404, "Booking not found")
        if b.user_id != user.id:
            raise HTTPException(403, "Not your booking")
        b.status = "cancelled"
        return booking_out(b)

# ---------- my bookings ----------
@app.get("/api/me/bookings")
def my_bookings(user: User = Depends(current_user)):
    with SessionLocal() as db:
        holds = db.scalars(select(Hold).where(Hold.user_id == user.id, Hold.status != "confirmed")
                           .order_by(Hold.id.desc())).all()
        books = db.scalars(select(Booking).where(Booking.user_id == user.id)
                           .order_by(Booking.id.desc())).all()
        names = {e.id: e.name for e in db.scalars(select(Event)).all()}
    return {"holds": [{**hold_out(h), "event_name": names[h.event_id]} for h in holds],
            "bookings": [{**booking_out(b), "event_name": names[b.event_id]} for b in books]}

app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "static", html=True))
