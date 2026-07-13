import argparse
import json
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text


LEGACY_ASSIGNMENTS = {
    "Minh Nhi": "NhiVTM",
    "MoPT": "MoPT",
    "phuongnhi@lutech.ltd": "NhiHTP",
    "minhhau113": "HauNM",
    "nghia3162004": "NghiaBH",
    "B21DCTM057": "LyDNH",
    "DuyenNTM8686": "DuyenNTM",
    "huyentrangnguyen@lutech.ltd": "TrangNTH",
    "huunghia@lutech.ltd": "NghiaBH",
    "Duyên": "DuyenNTM",
    "duyen@lutech.ltd": "DuyenNTM",
    "phanthimo": "MoPT",
    "mni.tzyy": "VyHTT",
    "minhhau113@@": "HauNM",
    "phuongnhi": "NhiHTP",
    "huyentrang": "TrangNTH",
}


def _load_changes(connection):
    rows = connection.execute(text("""
        SELECT id, username, seller_name
        FROM users
        WHERE role = 'user'
        ORDER BY id
    """)).mappings().all()
    changes = []
    for row in rows:
        target = LEGACY_ASSIGNMENTS.get(row["username"])
        if target and row["seller_name"] != target:
            changes.append({
                "id": row["id"],
                "username": row["username"],
                "old_seller_name": row["seller_name"],
                "new_seller_name": target,
            })
    return changes


def _validate_targets(connection):
    target_names = sorted(set(LEGACY_ASSIGNMENTS.values()))
    available = set(connection.execute(text("""
        SELECT seller_name
        FROM sellers
        WHERE seller_name = ANY(:seller_names)
    """), {"seller_names": target_names}).scalars())
    missing = sorted(set(target_names) - available)
    if missing:
        raise RuntimeError(f"Seller records are missing: {', '.join(missing)}")


def repair_assignments(database_url, apply=False):
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            _validate_targets(connection)
            changes = _load_changes(connection)

        print(json.dumps({"apply": apply, "changes": changes}, ensure_ascii=False, indent=2))
        if not apply or not changes:
            return changes

        canonical_names = set(LEGACY_ASSIGNMENTS.values())
        legacy_aliases = sorted({
            change["old_seller_name"]
            for change in changes
            if change["old_seller_name"]
            and change["old_seller_name"] not in canonical_names
        })
        with engine.begin() as connection:
            for change in changes:
                connection.execute(text("""
                    UPDATE users
                    SET seller_name = :seller_name, updated_at = NOW()
                    WHERE id = :id
                """), {
                    "id": change["id"],
                    "seller_name": change["new_seller_name"],
                })
                connection.execute(text("""
                    INSERT INTO audit_logs (
                        actor_username, actor_role, action, resource_type,
                        resource_key, details
                    ) VALUES (
                        'system:seller-assignment-repair', 'admin', 'update',
                        'user', :resource_key, CAST(:details AS JSONB)
                    )
                """), {
                    "resource_key": str(change["id"]),
                    "details": json.dumps({
                        "username": change["username"],
                        "old_seller_name": change["old_seller_name"],
                        "seller_name": change["new_seller_name"],
                    }, ensure_ascii=True),
                })

            for alias in legacy_aliases:
                connection.execute(text("""
                    DELETE FROM sellers s
                    WHERE s.seller_name = :alias
                      AND NOT EXISTS (SELECT 1 FROM users u WHERE u.seller_name = s.seller_name)
                      AND NOT EXISTS (SELECT 1 FROM shops sh WHERE sh.user_name = s.seller_name)
                      AND NOT EXISTS (
                          SELECT 1 FROM creator_statuses cs
                          WHERE cs.user_name = s.seller_name
                      )
                """), {"alias": alias})
        return changes
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(
        description="Repair seller assignments created by the legacy username mapping."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the displayed changes. Without this flag the command is read-only.",
    )
    args = parser.parse_args()

    load_dotenv()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    repair_assignments(database_url, apply=args.apply)


if __name__ == "__main__":
    main()
