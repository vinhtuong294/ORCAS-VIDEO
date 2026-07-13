import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://orcas_user:orcas_password@localhost:5433/orcas_prod",
)
engine = create_engine(DATABASE_URL)
def clear_data():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE tiktok_videos CASCADE;"))
        conn.execute(text("TRUNCATE TABLE creator_upload_status CASCADE;"))

    print("Cleared data:")
    print("   - tiktok_videos")
    print("   - creator_upload_status")

if __name__ == "__main__":
    clear_data()
