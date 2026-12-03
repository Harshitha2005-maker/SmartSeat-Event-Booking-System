# SeatLock

Booking backend for limited-capacity events. FastAPI + PostgreSQL + SQLAlchemy + Alembic + JWT, with a plain HTML/JS frontend.

## Run locally
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && export $(grep -v '^#' .env | xargs)
createdb seatlock && createdb seatlock_test
alembic upgrade head
uvicorn app.main:app --reload     # http://localhost:8000  (API docs: /docs)
pytest -v                         # needs seatlock_test database
```

## Deploy (Render, free tier)
1. Create a PostgreSQL instance; copy its internal URL.
2. New Web Service from this repo. Build: `pip install -r requirements.txt`. Start: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
3. Env vars: `DATABASE_URL`, `JWT_SECRET` (long random string), optional `HOLD_TTL_SECONDS`, `MAX_SEATS_PER_HOLD`.

## How each guarantee is enforced
| Guarantee | Mechanism |
|---|---|
| G1 no oversell | `SELECT ... FOR UPDATE` on the event row inside a transaction; availability is computed in SQL after the lock, so claims on one event are serialised by Postgres. CHECK constraints on seats and capacity. |
| G2 expiry | Holds count only while `status='active' AND expires_at > clock_timestamp()` (lazy expiry in every query) plus a background sweeper that marks them `expired`. |
| G3 idempotent confirm | Hold row is locked; a booking is looked up by `(user_id, idempotency_key)` and returned if present. Unique constraints on `(user_id, idempotency_key)` and `hold_id` are the backstop. |
| G4 owners only | Every confirm/cancel loads the row and returns 403 if `user_id` differs from the JWT user. |
| G5 reconcile | One formula in one place: `capacity - active_holds - confirmed_bookings`, returned by the API with its parts. Tests assert it. |

## API
`POST /api/signup` `POST /api/login` `POST /api/events` `GET /api/events` `GET /api/events/{id}` `POST /api/events/{id}/holds` `POST /api/holds/{id}/confirm` (header `Idempotency-Key`) `DELETE /api/holds/{id}` `DELETE /api/bookings/{id}` `GET /api/me/bookings`
