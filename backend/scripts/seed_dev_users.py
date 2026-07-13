import argparse
import os

import bcrypt
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


DEFAULT_PASSWORD = "DevOnly@123"


def table_exists(conn, table_name):
    return conn.execute(
        text("SELECT to_regclass(:table_name) IS NOT NULL"),
        {"table_name": f"public.{table_name}"},
    ).scalar()


def seed_dev_users(database_url, confirmed_database, password):
    url = make_url(database_url)
    database_name = url.database or ""
    if confirmed_database != database_name:
        raise RuntimeError("--confirm-database must exactly match the target database")
    if not database_name.endswith("_dev"):
        raise RuntimeError("Refusing to reset users in a database whose name does not end with '_dev'")

    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    engine = create_engine(database_url, pool_pre_ping=True)

    with engine.begin() as conn:
        if not table_exists(conn, "users") or not table_exists(conn, "shops"):
            raise RuntimeError("The restored database must contain users and shops tables")

        conn.execute(text("TRUNCATE TABLE users RESTART IDENTITY CASCADE"))
        if table_exists(conn, "ai_trend_feedback"):
            conn.execute(text("TRUNCATE TABLE ai_trend_feedback RESTART IDENTITY"))

        conn.execute(
            text("""
                INSERT INTO users (
                    full_name, username, email, role, seller_name,
                    approval_status, password_hash
                ) VALUES (
                    'Development Admin', 'devadmin', 'devadmin@example.invalid',
                    'admin', NULL, 'approved', :password_hash
                )
            """),
            {"password_hash": password_hash},
        )

        seller_names = conn.execute(text("""
            SELECT DISTINCT TRIM(user_name)
            FROM shops
            WHERE user_name IS NOT NULL AND TRIM(user_name) <> ''
            ORDER BY TRIM(user_name)
        """)).scalars().all()

        for index, seller_name in enumerate(seller_names, start=1):
            username = f"seller{index:02d}"
            conn.execute(
                text("""
                    INSERT INTO users (
                        full_name, username, email, role, seller_name,
                        approval_status, password_hash
                    ) VALUES (
                        :full_name, :username, :email, 'user', :seller_name,
                        'approved', :password_hash
                    )
                """),
                {
                    "full_name": f"Development Seller {index:02d}",
                    "username": username,
                    "email": f"{username}@example.invalid",
                    "seller_name": seller_name,
                    "password_hash": password_hash,
                },
            )

    engine.dispose()
    print(f"Created devadmin and {len(seller_names)} seller accounts.")
    print(f"Development password: {password}")


def main():
    parser = argparse.ArgumentParser(description="Replace restored users with safe development accounts.")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--confirm-database", required=True)
    parser.add_argument("--password", default=os.getenv("DEV_SEED_PASSWORD", DEFAULT_PASSWORD))
    args = parser.parse_args()

    if not args.database_url:
        raise RuntimeError("DATABASE_URL or --database-url is required")
    seed_dev_users(args.database_url, args.confirm_database, args.password)


if __name__ == "__main__":
    main()
