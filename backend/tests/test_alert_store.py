import os
import sys
from datetime import datetime, timedelta, timezone

import pytest


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.rbac_service import (
    ALERT_SLA_HOURS,
    alert_deadline,
    alert_is_overdue,
    alert_signature,
    normalize_alert_handling_note,
)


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


def test_alert_deadline_is_exactly_72_hours_after_first_seen():
    first_seen = datetime(2026, 7, 14, 2, 0, tzinfo=timezone.utc)

    assert ALERT_SLA_HOURS == 72
    assert alert_deadline(first_seen) == first_seen + timedelta(days=3)


def test_alert_overdue_requires_active_status_and_expired_deadline():
    now = datetime(2026, 7, 17, 2, 0, tzinfo=timezone.utc)
    deadline = now

    assert alert_is_overdue("active", deadline, now)
    assert not alert_is_overdue("active", deadline + timedelta(minutes=1), now)
    assert not alert_is_overdue("resolved", deadline, now)
    assert not alert_is_overdue("dismissed", deadline, now)


def test_resolve_and_dismiss_require_a_note():
    with pytest.raises(ValueError, match="note is required"):
        normalize_alert_handling_note("resolved", "   ")
    with pytest.raises(ValueError, match="note is required"):
        normalize_alert_handling_note("dismissed", None)

    assert normalize_alert_handling_note("resolved", "  Contacted seller  ") == "Contacted seller"
    assert normalize_alert_handling_note("active", None) is None
