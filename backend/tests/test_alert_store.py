import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.rbac_service import alert_signature


def test_alert_signature_is_stable_and_seller_scoped():
    alert = {
        "type": "order_breakout",
        "entity": {
            "video_id": None,
            "product": "Product A",
            "creator_name": "Channel A",
            "shop_name": "Shop A",
            "user_name": "Seller A",
        },
        "report_date": "2026-07-07",
    }

    assert alert_signature(alert) == (
        "order_breakout||Product A|Channel A|Shop A|Seller A|2026-07-07"
    )
    assert alert_signature({**alert}) == alert_signature(alert)
