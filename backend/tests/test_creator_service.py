from datetime import date

import services.creator_service as creator_service


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows


class FakeDb:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_args, **_kwargs):
        return FakeResult(self.rows)


def test_data_status_keeps_same_creator_separate_per_shop():
    rows = [
        ("samecreator", date(2026, 7, 2), "", 12, 3, "NhiVTM", "SA82", "active", "active", True),
        ("samecreator", date(2026, 7, 3), "", 8, 1, "NhiVTM", "SA77", "die", "active", True),
    ]

    data = creator_service.get_data_status(FakeDb(rows))

    assert data["creators"] == ["samecreator"]
    assert len(data["status_rows"]) == 2

    shops_by_key = {key: data["creators_info"][key]["shop"] for key in data["status_rows"]}
    sa82_key = next(key for key, shop in shops_by_key.items() if shop == "SA82")
    sa77_key = next(key for key, shop in shops_by_key.items() if shop == "SA77")

    assert data["creators_info"][sa82_key]["creator_name"] == "samecreator"
    assert data["creators_info"][sa82_key]["shop_status"] == "active"
    assert data["creators_info"][sa82_key]["creator_status"] == "active"
    assert data["matrix"]["ALL"][sa82_key]["2026-07-02"]["imported"] is True
    assert "2026-07-03" not in data["matrix"]["ALL"][sa82_key]

    assert data["creators_info"][sa77_key]["creator_name"] == "samecreator"
    assert data["creators_info"][sa77_key]["shop_status"] == "die"
    assert data["matrix"]["ALL"][sa77_key]["2026-07-03"]["imported"] is True
    assert "2026-07-02" not in data["matrix"]["ALL"][sa77_key]

    assert data["shop_status_rows"] == ["SA77", "SA82"]
    assert data["shop_matrix"]["ALL"]["SA82"]["2026-07-02"]["imported"] is True
    assert "2026-07-03" not in data["shop_matrix"]["ALL"]["SA82"]
    assert data["shop_matrix"]["ALL"]["SA77"]["2026-07-03"]["imported"] is True
    assert "2026-07-02" not in data["shop_matrix"]["ALL"]["SA77"]


def test_creator_status_returns_rows_per_shop_account(monkeypatch):
    rows = [
        ("samecreator", "SA82", "NhiVTM", "active"),
        ("samecreator", "SA77", "NhiVTM", "active"),
    ]
    monkeypatch.setattr(creator_service, "_create_creators_schema", lambda _db: None)

    data = creator_service.list_creators_status(FakeDb(rows))

    assert data == [
        {"creator_name": "samecreator", "shop_name": "SA82", "user_name": "NhiVTM", "status": "active", "updated_at": None},
        {"creator_name": "samecreator", "shop_name": "SA77", "user_name": "NhiVTM", "status": "active", "updated_at": None},
    ]
