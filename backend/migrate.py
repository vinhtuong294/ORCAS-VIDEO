import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://orcas_user:orcas_password@localhost:5433/orcas_prod",
)

engine = create_engine(DATABASE_URL)


def upgrade_database():
    queries = [
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS report_date DATE;",
        "ALTER TABLE tiktok_videos DROP CONSTRAINT IF EXISTS tiktok_videos_video_id_time_key;",
        "ALTER TABLE tiktok_videos DROP CONSTRAINT IF EXISTS unique_video_report;",
        "ALTER TABLE creator_upload_status DROP CONSTRAINT IF EXISTS unique_creator_report;",
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'unique_video_report_user'
            ) THEN
                ALTER TABLE tiktok_videos
                ADD CONSTRAINT unique_video_report_user UNIQUE (user_name, video_id, report_date);
            END IF;
        END $$;
        """,
        "ALTER TABLE creator_upload_status ADD COLUMN IF NOT EXISTS shop_name TEXT;",
        "UPDATE creator_upload_status SET shop_name = '' WHERE shop_name IS NULL;",
        "ALTER TABLE creator_upload_status DROP CONSTRAINT IF EXISTS unique_creator_report_user;",
        "DROP INDEX IF EXISTS ux_creator_upload_user;",
        """
        DELETE FROM creator_upload_status a
        USING creator_upload_status b
        WHERE a.id < b.id
          AND COALESCE(a.user_name, '') = COALESCE(b.user_name, '')
          AND COALESCE(a.shop_name, '') = COALESCE(b.shop_name, '')
          AND COALESCE(a.creator_name, '') = COALESCE(b.creator_name, '')
          AND CAST(a.report_date AS DATE) = CAST(b.report_date AS DATE);
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_creator_upload_user_shop
        ON creator_upload_status (user_name, shop_name, creator_name, report_date);
        """,
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS product_id TEXT;",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS diagnosis TEXT;",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS video_sku_orders INTEGER;",
        "ALTER TABLE tiktok_videos ADD COLUMN IF NOT EXISTS ctor_sku_rate NUMERIC;",
        "CREATE INDEX IF NOT EXISTS ix_tiktok_videos_product_id ON tiktok_videos (product_id);",
        r"UPDATE tiktok_videos SET product_id = regexp_replace(product, '^.*\((\d+)\)[^()]*$', '\1') "
        r"WHERE product ~ '\(\d+\)' AND (product_id IS NULL OR product_id = '');",
    ]

    with engine.connect() as conn:
        print("Starting database migration...")
        for query in queries:
            try:
                conn.execute(text(query))
                conn.commit()
                print(f"OK: {query[:50]}...")
            except Exception as exc:
                conn.rollback()
                print(f"ERROR running: {query[:50]}...")
                print(f"   Detail: {exc}")
        print("Database migration completed.")


if __name__ == "__main__":
    upgrade_database()
