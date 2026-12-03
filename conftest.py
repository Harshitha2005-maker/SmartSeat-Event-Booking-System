import os
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/seatlock_test")
os.environ["BCRYPT_ROUNDS"] = "4"
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.core import engine, Base, SessionLocal, make_token
from app import models
from app.main import app

@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
    yield

def make_user(n):
    with SessionLocal.begin() as db:
        u = models.User(email=f"u{n}@t.io", name=f"U{n}", password_hash="x")
        db.add(u); db.flush()
        return u.id, {"Authorization": f"Bearer {make_token(u.id)}"}

@pytest.fixture
def client():
    return TestClient(app)

def new_client():
    return TestClient(app)
