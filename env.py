from alembic import context
from app.core import engine, Base
from app import models  # noqa: F401

def run():
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
run()
