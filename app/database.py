from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Use shared in-memory SQLite to avoid filesystem I/O issues in this environment.
engine = create_engine(
    "sqlite:///file:agent_network?mode=memory&cache=shared&uri=true",
    connect_args={"check_same_thread": False, "uri": True},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
