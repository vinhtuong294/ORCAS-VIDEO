import json
from datetime import date, datetime, timedelta, timezone
from threading import Lock

from sqlalchemy import text

from services.media_service import ensure_media_schema


_SCHEMA_LOCK = Lock()
_SCHEMA_READY = False
ADMIN_SCOPE = "__admin__"
DENY_SCOPE = "__deny__"
ALERT_SLA_HOURS = 72
MAX_ALERT_NOTE_LENGTH = 2000


def set_database_scope(db, seller_scope, lead_user_id=None):
    """Store the scope on the ORM session and apply it to this transaction.

    The database module reapplies this value whenever SQLAlchemy starts a new
    transaction, including after a commit checks out a different connection.
    """
    seller_scope = str(seller_scope or DENY_SCOPE)
    lead_user_id = str(lead_user_id or "")
    db.info["seller_scope"] = seller_scope
    db.info["lead_user_id"] = lead_user_id
    db.execute(
        text("SELECT set_config('app.seller_scope', :seller_scope, true)"),
        {"seller_scope": seller_scope},
    )
    db.execute(
        text("SELECT set_config('app.lead_user_id', :lead_user_id, true)"),
        {"lead_user_id": lead_user_id},
    )


def ensure_rbac_schema(db):
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    with _SCHEMA_LOCK:
        if _SCHEMA_READY:
            return

        # Media is a tenant-scoped dimension. Create it before applying the
        # same forced row-level policy used by the operational fact tables.
        ensure_media_schema(db)

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS sellers (
                seller_name TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                CONSTRAINT sellers_status_check CHECK (status IN ('active', 'inactive'))
            )
        """))
        db.execute(text("""
            INSERT INTO sellers (seller_name)
            SELECT seller_name
            FROM (
                SELECT TRIM(user_name) AS seller_name FROM shops
                UNION
                SELECT TRIM(user_name) AS seller_name FROM tiktok_videos
                UNION
                SELECT TRIM(seller_name) AS seller_name FROM users
            ) source
            WHERE seller_name IS NOT NULL AND seller_name <> ''
            ON CONFLICT (seller_name) DO NOTHING
        """))
        db.execute(text("UPDATE users SET seller_name = NULL WHERE TRIM(COALESCE(seller_name, '')) = ''"))
        db.execute(text("UPDATE users SET role = 'user' WHERE role IS NULL OR role NOT IN ('admin', 'lead', 'user')"))
        db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"))
        db.execute(text("ALTER TABLE shops ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS creators (
                creator_name TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'active'
            )
        """))
        db.execute(text("ALTER TABLE creators ADD COLUMN IF NOT EXISTS died_on DATE"))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS creator_statuses (
                user_name TEXT NOT NULL REFERENCES sellers(seller_name) ON UPDATE CASCADE ON DELETE RESTRICT,
                shop_name TEXT NOT NULL REFERENCES shops(shop_name) ON UPDATE CASCADE ON DELETE CASCADE,
                creator_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                died_on DATE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_name, shop_name, creator_name),
                CONSTRAINT creator_statuses_status_check CHECK (status IN ('active', 'die'))
            )
        """))
        db.execute(text("""
            INSERT INTO creator_statuses (user_name, shop_name, creator_name, status, died_on)
            SELECT DISTINCT
                t.user_name,
                t.shop_name,
                t.creator_name,
                COALESCE(c.status, 'active'),
                c.died_on
            FROM tiktok_videos t
            LEFT JOIN creators c ON c.creator_name = t.creator_name
            WHERE t.user_name IS NOT NULL AND t.user_name <> ''
              AND t.shop_name IS NOT NULL AND t.shop_name <> ''
              AND t.creator_name IS NOT NULL AND t.creator_name <> ''
            ON CONFLICT (user_name, shop_name, creator_name) DO NOTHING
        """))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS alert_user_states (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                alert_key TEXT NOT NULL,
                dismissed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, alert_key)
            )
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS alert_events (
                seller_name TEXT NOT NULL,
                alert_key TEXT NOT NULL,
                payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                status TEXT NOT NULL DEFAULT 'active',
                occurred_on DATE,
                first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                deadline_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '72 hours'),
                status_changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                handled_by TEXT,
                handled_at TIMESTAMPTZ,
                handling_note TEXT,
                PRIMARY KEY (seller_name, alert_key),
                CONSTRAINT alert_events_status_check CHECK (status IN ('active', 'resolved', 'dismissed'))
            )
        """))
        db.execute(text("ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS deadline_at TIMESTAMPTZ"))
        db.execute(text("ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS handled_at TIMESTAMPTZ"))
        db.execute(text("ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS handling_note TEXT"))
        db.execute(text("""
            UPDATE alert_events
            SET deadline_at = first_seen_at + INTERVAL '72 hours'
            WHERE deadline_at IS NULL
        """))
        db.execute(text("""
            ALTER TABLE alert_events
            ALTER COLUMN deadline_at SET DEFAULT (NOW() + INTERVAL '72 hours')
        """))
        db.execute(text("ALTER TABLE alert_events ALTER COLUMN deadline_at SET NOT NULL"))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS lead_members (
                lead_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                member_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (lead_user_id, member_user_id),
                CONSTRAINT lead_members_not_self CHECK (lead_user_id <> member_user_id)
            )
        """))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_lead_members_member ON lead_members (member_user_id)"))
        db.execute(text("""
            DELETE FROM lead_members membership
            USING users lead, users member
            WHERE membership.lead_user_id = lead.id
              AND membership.member_user_id = member.id
              AND (
                  lead.role <> 'lead'
                  OR member.role <> 'user'
                  OR member.approval_status <> 'approved'
                  OR member.seller_name IS NULL
              )
        """))
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id BIGSERIAL PRIMARY KEY,
                actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                actor_username TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                seller_name TEXT,
                action TEXT NOT NULL,
                resource_type TEXT NOT NULL,
                resource_key TEXT NOT NULL,
                details JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """))

        db.execute(text("CREATE INDEX IF NOT EXISTS ix_tiktok_videos_shop_report ON tiktok_videos (shop_name, report_date)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_tiktok_videos_user_report ON tiktok_videos (user_name, report_date)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_tiktok_videos_creator_report ON tiktok_videos (creator_name, report_date)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_tiktok_videos_report_date ON tiktok_videos (report_date)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_creator_upload_scope ON creator_upload_status (user_name, shop_name, report_date)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_audit_logs_actor_created ON audit_logs (actor_username, created_at DESC)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_audit_logs_resource ON audit_logs (resource_type, resource_key, created_at DESC)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_alert_events_seller_status ON alert_events (seller_name, status, first_seen_at DESC)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_alert_events_last_seen ON alert_events (last_seen_at DESC)"))
        db.execute(text("CREATE INDEX IF NOT EXISTS ix_alert_events_status_deadline ON alert_events (status, deadline_at)"))

        db.execute(text("DROP INDEX IF EXISTS uniq_user_video_date"))
        db.execute(text("DROP INDEX IF EXISTS ux_video_user_date"))
        db.execute(text("DROP INDEX IF EXISTS unique_video_report"))

        db.execute(text("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'shops_seller_fk') THEN
                    ALTER TABLE shops
                    ADD CONSTRAINT shops_seller_fk FOREIGN KEY (user_name)
                    REFERENCES sellers(seller_name) ON UPDATE CASCADE ON DELETE RESTRICT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_seller_fk') THEN
                    ALTER TABLE users
                    ADD CONSTRAINT users_seller_fk FOREIGN KEY (seller_name)
                    REFERENCES sellers(seller_name) ON UPDATE CASCADE ON DELETE SET NULL;
                END IF;
                ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check;
                ALTER TABLE users
                ADD CONSTRAINT users_role_check CHECK (role IN ('admin', 'lead', 'user'));
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_approval_check') THEN
                    ALTER TABLE users
                    ADD CONSTRAINT users_approval_check CHECK (approval_status IN ('pending', 'approved'));
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'shops_status_check') THEN
                    ALTER TABLE shops
                    ADD CONSTRAINT shops_status_check CHECK (status IN ('active', 'pending', 'die'));
                END IF;
            END $$
        """))

        for table_name in (
            "shops",
            "tiktok_videos",
            "creator_upload_status",
            "creator_statuses",
            "media_assets",
            "prediction_results",
        ):
            db.execute(text(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY"))
            db.execute(text(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY"))
            db.execute(text(f"DROP POLICY IF EXISTS seller_scope_policy ON {table_name}"))
            db.execute(text(f"""
                CREATE POLICY seller_scope_policy ON {table_name}
                USING (
                    current_setting('app.seller_scope', true) = '{ADMIN_SCOPE}'
                    OR user_name = current_setting('app.seller_scope', true)
                    OR EXISTS (
                        SELECT 1
                        FROM lead_members membership
                        JOIN users member ON member.id = membership.member_user_id
                        WHERE membership.lead_user_id = NULLIF(current_setting('app.lead_user_id', true), '')::INTEGER
                          AND member.role = 'user'
                          AND member.approval_status = 'approved'
                          AND member.seller_name = user_name
                    )
                )
                WITH CHECK (
                    current_setting('app.seller_scope', true) = '{ADMIN_SCOPE}'
                    OR user_name = current_setting('app.seller_scope', true)
                )
            """))
        db.execute(text("ALTER TABLE alert_events ENABLE ROW LEVEL SECURITY"))
        db.execute(text("ALTER TABLE alert_events FORCE ROW LEVEL SECURITY"))
        db.execute(text("DROP POLICY IF EXISTS seller_scope_policy ON alert_events"))
        db.execute(text(f"""
            CREATE POLICY seller_scope_policy ON alert_events
            USING (
                current_setting('app.seller_scope', true) = '{ADMIN_SCOPE}'
                OR seller_name = current_setting('app.seller_scope', true)
                OR EXISTS (
                    SELECT 1
                    FROM lead_members membership
                    JOIN users member ON member.id = membership.member_user_id
                    WHERE membership.lead_user_id = NULLIF(current_setting('app.lead_user_id', true), '')::INTEGER
                      AND member.role = 'user'
                      AND member.approval_status = 'approved'
                      AND member.seller_name = seller_name
                )
            )
            WITH CHECK (
                current_setting('app.seller_scope', true) = '{ADMIN_SCOPE}'
                OR seller_name = current_setting('app.seller_scope', true)
            )
        """))
        db.commit()
        _SCHEMA_READY = True


def list_sellers(db):
    ensure_rbac_schema(db)
    rows = db.execute(text("""
        SELECT s.seller_name,
               COUNT(DISTINCT sh.shop_name) AS shop_count,
               COUNT(DISTINCT u.id) AS user_count
        FROM sellers s
        LEFT JOIN shops sh ON sh.user_name = s.seller_name
        LEFT JOIN users u ON u.seller_name = s.seller_name
        GROUP BY s.seller_name
        ORDER BY s.seller_name
    """)).mappings().all()
    return [dict(row) for row in rows]


def ensure_seller_record(db, seller_name):
    ensure_rbac_schema(db)
    seller_name = str(seller_name or "").strip()
    if not seller_name:
        raise ValueError("Seller name is required")
    db.execute(text("""
        INSERT INTO sellers (seller_name, updated_at)
        VALUES (:seller_name, NOW())
        ON CONFLICT (seller_name) DO UPDATE SET updated_at = EXCLUDED.updated_at
    """), {"seller_name": seller_name})
    db.commit()
    return seller_name


def dismissed_alert_keys(db, username):
    ensure_rbac_schema(db)
    rows = db.execute(text("""
        SELECT state.alert_key
        FROM alert_user_states state
        JOIN users u ON u.id = state.user_id
        WHERE u.username = :username
        ORDER BY state.dismissed_at DESC
    """), {"username": username}).scalars().all()
    return list(rows)


def dismiss_alert(db, username, alert_key):
    ensure_rbac_schema(db)
    result = db.execute(text("""
        INSERT INTO alert_user_states (user_id, alert_key, dismissed_at)
        SELECT id, :alert_key, NOW() FROM users WHERE username = :username
        ON CONFLICT (user_id, alert_key) DO UPDATE SET dismissed_at = EXCLUDED.dismissed_at
    """), {"username": username, "alert_key": alert_key})
    if result.rowcount == 0:
        raise ValueError("User not found")
    db.commit()


def restore_alert(db, username, alert_key):
    ensure_rbac_schema(db)
    db.execute(text("""
        DELETE FROM alert_user_states state
        USING users u
        WHERE state.user_id = u.id
          AND u.username = :username
          AND state.alert_key = :alert_key
    """), {"username": username, "alert_key": alert_key})
    db.commit()


def alert_signature(alert):
    entity = (alert or {}).get("entity") or {}
    values = (
        (alert or {}).get("type"),
        entity.get("video_id"),
        entity.get("product"),
        entity.get("creator_name"),
        entity.get("shop_name"),
        entity.get("user_name"),
        (alert or {}).get("report_date"),
    )
    return "|".join("" if value is None else str(value) for value in values)


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    item = getattr(value, "item", None)
    if callable(item):
        return item()
    return str(value)


def _alert_seller_name(alert, fallback_seller=None):
    entity = (alert or {}).get("entity") or {}
    seller_name = str(entity.get("user_name") or fallback_seller or "").strip()
    return seller_name or "__unassigned__"


def alert_deadline(first_seen_at):
    if first_seen_at is None:
        return None
    if first_seen_at.tzinfo is None:
        first_seen_at = first_seen_at.replace(tzinfo=timezone.utc)
    return first_seen_at + timedelta(hours=ALERT_SLA_HOURS)


def alert_is_overdue(status, deadline_at, now=None):
    if status != "active" or deadline_at is None:
        return False
    if deadline_at.tzinfo is None:
        deadline_at = deadline_at.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now >= deadline_at


def normalize_alert_handling_note(status, note):
    if status == "active":
        return None
    value = str(note or "").strip()
    if not value:
        raise ValueError("A note is required when resolving or dismissing an alert")
    if len(value) > MAX_ALERT_NOTE_LENGTH:
        raise ValueError(f"Alert note must be at most {MAX_ALERT_NOTE_LENGTH} characters")
    return value


def persist_alert_events(db, alerts, fallback_seller=None):
    """Persist detector output without resetting notification/action timestamps."""
    ensure_rbac_schema(db)
    rows = []
    for alert in alerts or []:
        alert_key = alert_signature(alert)
        seller_name = _alert_seller_name(alert, fallback_seller)
        payload = {**alert, "alert_key": alert_key}
        rows.append({
            "seller_name": seller_name,
            "alert_key": alert_key,
            "payload": json.dumps(payload, ensure_ascii=True, default=_json_default),
            "occurred_on": alert.get("report_date") or None,
        })

    if not rows:
        return

    db.execute(text("""
        INSERT INTO alert_events (
            seller_name, alert_key, payload, occurred_on,
            first_seen_at, last_seen_at, deadline_at, status_changed_at
        ) VALUES (
            :seller_name, :alert_key, CAST(:payload AS JSONB), CAST(:occurred_on AS DATE),
            NOW(), NOW(), NOW() + INTERVAL '72 hours', NOW()
        )
        ON CONFLICT (seller_name, alert_key) DO UPDATE SET
            payload = EXCLUDED.payload,
            occurred_on = COALESCE(EXCLUDED.occurred_on, alert_events.occurred_on),
            last_seen_at = NOW()
    """), rows)
    db.commit()


def list_alert_events(db, seller_names=None, shop_name=None, creator_name=None, types=None, limit=500):
    ensure_rbac_schema(db)
    rows = db.execute(text("""
        SELECT seller_name, alert_key, payload, status, occurred_on,
               first_seen_at, last_seen_at, deadline_at, status_changed_at,
               handled_by, handled_at, handling_note
        FROM alert_events
        ORDER BY first_seen_at DESC
        LIMIT :limit
    """), {"limit": max(1, min(int(limit), 2000))}).mappings().all()

    wanted_sellers = {value.strip() for value in (seller_names or []) if value and value.strip()}
    wanted_types = {value.strip() for value in (types or []) if value and value.strip()}
    now = datetime.now(timezone.utc)
    events = []
    for row in rows:
        if wanted_sellers and row["seller_name"] not in wanted_sellers:
            continue
        payload = row["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        payload = dict(payload or {})
        entity = payload.get("entity") or {}
        if shop_name and entity.get("shop_name") != shop_name:
            continue
        if creator_name and entity.get("creator_name") != creator_name:
            continue
        if wanted_types and payload.get("type") not in wanted_types:
            continue

        first_seen = row["first_seen_at"]
        if first_seen and first_seen.tzinfo is None:
            first_seen = first_seen.replace(tzinfo=timezone.utc)
        deadline = row["deadline_at"] or alert_deadline(first_seen)
        if deadline and deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        handled_at = row["handled_at"]
        if handled_at and handled_at.tzinfo is None:
            handled_at = handled_at.replace(tzinfo=timezone.utc)
        status = row["status"] or "active"
        remaining_seconds = int((deadline - now).total_seconds()) if status == "active" and deadline else None
        payload.update({
            "alert_key": row["alert_key"],
            "seller_name": row["seller_name"],
            "status": status,
            "occurred_on": row["occurred_on"].isoformat() if row["occurred_on"] else None,
            "first_seen_at": first_seen.isoformat() if first_seen else None,
            "last_seen_at": row["last_seen_at"].isoformat() if row["last_seen_at"] else None,
            "deadline_at": deadline.isoformat() if deadline else None,
            "status_changed_at": row["status_changed_at"].isoformat() if row["status_changed_at"] else None,
            "handled_by": row["handled_by"],
            "handled_at": handled_at.isoformat() if handled_at else None,
            "handling_note": row["handling_note"],
            "remaining_seconds": remaining_seconds,
            "is_overdue": alert_is_overdue(status, deadline, now),
        })
        events.append(payload)
    return events


def set_alert_event_status(db, payload, alert_key, status, seller_name=None, note=None):
    ensure_rbac_schema(db)
    if status not in {"active", "resolved", "dismissed"}:
        raise ValueError("Invalid alert status")
    handling_note = normalize_alert_handling_note(status, note)

    role = str((payload or {}).get("role") or "user")
    actor_seller = str((payload or {}).get("seller_name") or "").strip()
    if role != "admin":
        if not actor_seller:
            raise ValueError("Seller scope is required")
        if seller_name and seller_name != actor_seller:
            raise PermissionError("You can only update your own alerts")
        seller_name = actor_seller
    elif not seller_name:
        matches = db.execute(text("""
            SELECT seller_name FROM alert_events
            WHERE alert_key = :alert_key
            ORDER BY seller_name
            LIMIT 2
        """), {"alert_key": alert_key}).scalars().all()
        if len(matches) != 1:
            raise ValueError("Seller name is required for this alert")
        seller_name = matches[0]

    result = db.execute(text("""
        UPDATE alert_events
        SET status = :status,
            status_changed_at = NOW(),
            handled_by = CASE WHEN :status = 'active' THEN NULL ELSE :handled_by END,
            handled_at = CASE WHEN :status = 'active' THEN NULL ELSE NOW() END,
            handling_note = CASE WHEN :status = 'active' THEN NULL ELSE :handling_note END
        WHERE seller_name = :seller_name
          AND alert_key = :alert_key
        RETURNING deadline_at, handled_by, handled_at, handling_note
    """), {
        "status": status,
        "handled_by": str((payload or {}).get("sub") or "unknown"),
        "handling_note": handling_note,
        "seller_name": seller_name,
        "alert_key": alert_key,
    }).mappings().first()
    if not result:
        db.rollback()
        raise ValueError("Alert not found")
    db.commit()
    return {
        "status": status,
        "alert_key": alert_key,
        "seller_name": seller_name,
        "deadline_at": result["deadline_at"].isoformat() if result["deadline_at"] else None,
        "handled_by": result["handled_by"],
        "handled_at": result["handled_at"].isoformat() if result["handled_at"] else None,
        "handling_note": result["handling_note"],
        "is_overdue": False,
    }


def record_audit(db, payload, action, resource_type, resource_key, details=None):
    ensure_rbac_schema(db)
    username = str((payload or {}).get("sub") or "unknown")
    db.execute(text("""
        INSERT INTO audit_logs (
            actor_user_id, actor_username, actor_role, seller_name,
            action, resource_type, resource_key, details
        )
        SELECT id, :username, :role, :seller_name,
               :action, :resource_type, :resource_key, CAST(:details AS JSONB)
        FROM users
        WHERE username = :username
    """), {
        "username": username,
        "role": str((payload or {}).get("role") or "user"),
        "seller_name": (payload or {}).get("seller_name") or None,
        "action": action,
        "resource_type": resource_type,
        "resource_key": str(resource_key),
        "details": json.dumps(details or {}, ensure_ascii=True, default=str),
    })
    db.commit()
