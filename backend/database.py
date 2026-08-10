import os
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from dotenv import load_dotenv
from services.rbac_service import DENY_SCOPE, set_database_scope
load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://orcas_user:orcas_password@localhost:5433/orcas_prod",
)

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "20")),
    pool_timeout=int(os.getenv("DB_POOL_TIMEOUT", "30")),
    pool_recycle=int(os.getenv("DB_POOL_RECYCLE", "1800")),
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@event.listens_for(Session, "after_begin")
def _apply_database_scope(session, _transaction, connection):
    scope = str(session.info.get("seller_scope") or DENY_SCOPE)
    lead_user_id = str(session.info.get("lead_user_id") or "")
    connection.execute(
        text("SELECT set_config('app.seller_scope', :seller_scope, true)"),
        {"seller_scope": scope},
    )
    connection.execute(
        text("SELECT set_config('app.lead_user_id', :lead_user_id, true)"),
        {"lead_user_id": lead_user_id},
    )

def get_db():
    db = SessionLocal()
    try:
        # Every API request starts denied. Authentication replaces this with
        # either the seller scope or the explicit admin scope.
        set_database_scope(db, DENY_SCOPE)
        yield db
    finally:
        db.rollback()
        db.info["seller_scope"] = DENY_SCOPE
        db.info["lead_user_id"] = ""
        db.close()
