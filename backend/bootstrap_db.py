import os
import re

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from services.prediction_store import ensure_prediction_schema
from services.rbac_service import ensure_rbac_schema


IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _identifier(value, name):
    value = str(value or "").strip()
    if not IDENTIFIER_RE.fullmatch(value):
        raise RuntimeError(f"Invalid {name}")
    return value


def _literal(value):
    return "'" + str(value or "").replace("'", "''") + "'"


def bootstrap_database():
    admin_url = os.getenv("ADMIN_DATABASE_URL")
    if not admin_url:
        raise RuntimeError("ADMIN_DATABASE_URL is required")

    app_user = _identifier(os.getenv("APP_DB_USER", "orcas_app"), "APP_DB_USER")
    app_password = os.getenv("APP_DB_PASSWORD")
    if not app_password:
        raise RuntimeError("APP_DB_PASSWORD is required")

    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    database_name = _identifier(engine.url.database, "database name")
    with engine.connect() as conn:
        role_exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
            {"role": app_user},
        ).scalar()
        if not role_exists:
            conn.execute(text(
                f"CREATE ROLE {app_user} LOGIN PASSWORD {_literal(app_password)} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
            ))
        else:
            conn.execute(text(
                f"ALTER ROLE {app_user} WITH LOGIN PASSWORD {_literal(app_password)} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
            ))
        conn.execute(text(f"GRANT CONNECT ON DATABASE {database_name} TO {app_user}"))
        conn.execute(text(f"GRANT USAGE, CREATE ON SCHEMA public TO {app_user}"))

    AdminSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with AdminSession() as db:
        ensure_prediction_schema(db)
        ensure_rbac_schema(db)

    with engine.connect() as conn:
        tables = conn.execute(text("""
            SELECT quote_ident(schemaname) || '.' || quote_ident(tablename)
            FROM pg_tables
            WHERE schemaname = 'public'
        """)).scalars().all()
        sequences = conn.execute(text("""
            SELECT quote_ident(sequence_schema) || '.' || quote_ident(sequence_name)
            FROM information_schema.sequences
            WHERE sequence_schema = 'public'
        """)).scalars().all()
        for table_name in tables:
            conn.execute(text(f"ALTER TABLE {table_name} OWNER TO {app_user}"))
        for sequence_name in sequences:
            conn.execute(text(f"ALTER SEQUENCE {sequence_name} OWNER TO {app_user}"))
        conn.execute(text(f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {app_user}"))
        conn.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app_user}"))

    engine.dispose()
    print(f"Database bootstrap complete for application role {app_user}.")


if __name__ == "__main__":
    bootstrap_database()
