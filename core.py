import os, datetime as dt
import bcrypt, jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

def _url():
    u = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/seatlock")
    if u.startswith("postgres://"):  # Render/Heroku style
        u = u.replace("postgres://", "postgresql://", 1)
    return u

DATABASE_URL = _url()
SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
HOLD_TTL = int(os.getenv("HOLD_TTL_SECONDS", "120"))
MAX_SEATS = int(os.getenv("MAX_SEATS_PER_HOLD", "10"))
SWEEP_EVERY = int(os.getenv("SWEEP_SECONDS", "15"))

engine = create_engine(DATABASE_URL, pool_size=20, max_overflow=20, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

def hash_pw(p: str) -> str:
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt(int(os.getenv("BCRYPT_ROUNDS", "12")))).decode()

def check_pw(p: str, h: str) -> bool:
    return bcrypt.checkpw(p.encode(), h.encode())

def make_token(user_id: int) -> str:
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=12)
    return jwt.encode({"sub": str(user_id), "exp": exp}, SECRET, algorithm="HS256")

def read_token(t: str) -> int:
    return int(jwt.decode(t, SECRET, algorithms=["HS256"])["sub"])
