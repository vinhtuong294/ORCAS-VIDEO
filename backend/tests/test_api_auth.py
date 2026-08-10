import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app
from database import get_db
from routes.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UserApprovalRequest,
    _hash_reset_token,
    _validate_account_seller_assignment,
    _validate_role,
    forgot_password,
    hash_password,
    login,
    request_scope_cache_key,
    register,
    require_shop_access,
    reset_password,
    scoped_user_filter,
    update_user_approval,
    verify_writable,
    verify_password,
    verify_token,
)
import routes.shops as shops_routes
import routes.ai as ai_routes
import routes.reports as reports_routes


def utc_now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row

    def fetchall(self):
        return []


class FakeAuthDb:
    def __init__(self, existing_user=None):
        self.existing_user = existing_user
        self.executed = []
        self.commits = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        self.executed.append((sql, params or {}))
        if "SELECT username, email FROM users" in sql:
            return FakeResult(self.existing_user)
        if "SELECT id, full_name, username, email" in sql and "password_hash" in sql:
            return FakeResult(self.existing_user)
        return FakeResult()

    def commit(self):
        self.commits += 1


class FakeApprovalDb:
    def __init__(self):
        self.executed = []
        self.commits = 0

    def execute(self, statement, params=None):
        self.executed.append((str(statement), params or {}))
        return FakeResult()

    def commit(self):
        self.commits += 1


class FakePasswordResetDb:
    def __init__(self, user=None, token_row=None):
        self.user = user
        self.token_row = token_row
        self.inserted_token = None
        self.updated_password_hash = None
        self.used_at = None
        self.executed = []
        self.commits = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.executed.append((sql, params))
        if "WHERE LOWER(email) = :email" in sql:
            return FakeResult(self.user)
        if "INSERT INTO password_reset_tokens" in sql:
            self.inserted_token = SimpleNamespace(
                id=1,
                user_id=params["user_id"],
                token_hash=params["token_hash"],
                expires_at=params["expires_at"],
                used_at=None,
            )
            self.token_row = self.inserted_token
            return FakeResult()
        if "FROM password_reset_tokens" in sql and "token_hash = :token_hash" in sql:
            if self.token_row and self.token_row.token_hash == params["token_hash"]:
                return FakeResult(self.token_row)
            return FakeResult()
        if "UPDATE users" in sql and "password_hash" in sql:
            self.updated_password_hash = params["password_hash"]
            return FakeResult()
        if "UPDATE password_reset_tokens" in sql:
            self.used_at = params["used_at"]
            return FakeResult()
        return FakeResult()

    def commit(self):
        self.commits += 1


PROTECTED_REQUESTS = [
    ("GET", "/shops", {}),
    ("POST", "/shops", {"json": {"shop_name": "Shop A", "user_name": "User A", "status": "active"}}),
    ("DELETE", "/shops?shop_name=Shop%20A", {}),
    ("DELETE", "/shops/delete-day?shop_name=Shop%20A&report_date=2026-06-30", {}),
    ("PATCH", "/shops/status?shop_name=Shop%20A", {"json": {"status": "active"}}),
    ("GET", "/creators", {}),
    ("GET", "/creators/data-status", {}),
    ("GET", "/creators/export", {}),
    ("POST", "/creators/rebuild-status", {}),
    ("GET", "/creators/status", {}),
    ("PATCH", "/creators/status?creator_name=Creator%20A&shop_name=Shop%20A", {"json": {"status": "active"}}),
    ("GET", "/videos/check-exists?shop_name=Shop%20A&report_date=2026-06-30", {}),
    (
        "POST",
        "/videos/import",
        {
            "data": {"report_date": "2026-06-30", "shop_name": "Shop A"},
            "files": {"file": ("videos.csv", b"video_id\nv1\n", "text/csv")},
        },
    ),
    ("DELETE", "/videos/delete", {"json": {"creator_name": "Creator A", "report_date": "2026-06-30"}}),
    ("GET", "/videos/original-summary", {}),
    ("GET", "/videos/original-detail", {}),
    ("GET", "/reports/summary", {}),
    ("GET", "/reports/entity-analytics?entity_type=product&entity_id=product-1", {}),
    ("GET", "/trending/videos/7659674886201281805/history?hours=24", {}),
    ("GET", "/reports/export", {}),
    ("GET", "/auth/users/1/team-members", {}),
    ("POST", "/media/video/prefetch", {"json": {"tokens": ["signed-token"]}}),
    ("POST", "/ai/chat", {"json": {"message": "hello"}}),
    ("GET", "/predict/by-creator", {}),
]


@pytest.fixture(autouse=True)
def clear_dependency_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path", "kwargs"), PROTECTED_REQUESTS)
def test_protected_routes_reject_missing_bearer_token(method, path, kwargs):
    client = TestClient(app)

    response = client.request(method, path, **kwargs)

    assert response.status_code == 401


def test_authorized_request_reaches_protected_handler(monkeypatch):
    app.dependency_overrides[verify_token] = lambda: {"sub": "tester", "role": "user", "seller_name": "tester"}
    app.dependency_overrides[get_db] = lambda: object()
    monkeypatch.setattr(shops_routes, "cached_json", lambda _key, _ttl, loader: loader())
    monkeypatch.setattr(shops_routes, "list_shops", lambda *_args, **_kwargs: {"shops": [{"shop_name": "Shop A"}]})
    client = TestClient(app)

    response = client.get("/shops", headers={"Authorization": "Bearer test-token"})

    assert response.status_code == 200
    assert response.json() == {"shops": [{"shop_name": "Shop A"}]}


def test_member_report_is_forced_to_assigned_seller(monkeypatch):
    captured = {}
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "member-a",
        "role": "user",
        "seller_name": "SellerA",
    }
    app.dependency_overrides[get_db] = lambda: object()
    monkeypatch.setattr(reports_routes, "cached_json", lambda _key, _ttl, loader: loader())

    def fake_report(_db, **kwargs):
        captured.update(kwargs)
        return {"daily": [], "top_products": [], "top_videos": []}

    monkeypatch.setattr(reports_routes, "get_report_summary", fake_report)
    client = TestClient(app)

    response = client.get(
        "/reports/summary?start_date=2026-07-08&end_date=2026-07-14",
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 200
    assert captured["user_name"] == "SellerA"


def test_member_entity_analytics_is_forced_to_assigned_seller(monkeypatch):
    captured = {}
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "member-a",
        "role": "user",
        "seller_name": "SellerA",
    }
    app.dependency_overrides[get_db] = lambda: object()
    def fake_cached_json(key, _ttl, loader):
        captured["cache_key"] = key
        return loader()

    monkeypatch.setattr(reports_routes, "cached_json", fake_cached_json)

    def fake_entity_analytics(_db, **kwargs):
        captured.update(kwargs)
        return {"entity": {"type": "product", "id": "product-1"}, "daily": []}

    monkeypatch.setattr(reports_routes, "get_entity_analytics", fake_entity_analytics)
    client = TestClient(app)

    response = client.get(
        (
            "/reports/entity-analytics?entity_type=product&entity_id=product-1"
            "&shop_name=Shop%20A&creator_name=Creator%20A&range_mode=LIFETIME"
        ),
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 200
    assert captured["user_name"] == "SellerA"
    assert captured["shop_name"] == "Shop A"
    assert captured["creator_name"] is None
    assert captured["range_mode"] == "lifetime"
    assert captured["start_date"] is None
    assert captured["end_date"] is None
    assert captured["cache_key"][0] == "entity_analytics_v4"
    assert "lifetime" in captured["cache_key"]


@pytest.mark.parametrize(
    "query",
    [
        "range_mode=forever",
        "range_mode=lifetime&start_date=2026-07-01",
    ],
)
def test_entity_analytics_rejects_invalid_range_mode_requests(monkeypatch, query):
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "member-a",
        "role": "user",
        "seller_name": "SellerA",
    }
    app.dependency_overrides[get_db] = lambda: object()
    monkeypatch.setattr(
        reports_routes,
        "cached_json",
        lambda _key, _ttl, loader: loader(),
    )
    client = TestClient(app)

    response = client.get(
        (
            "/reports/entity-analytics?entity_type=product&entity_id=product-1"
            f"&{query}"
        ),
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 400


def test_member_report_rejects_foreign_seller_filter():
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "member-a",
        "role": "user",
        "seller_name": "SellerA",
    }
    app.dependency_overrides[get_db] = lambda: object()
    client = TestClient(app)

    response = client.get(
        "/reports/summary?user_name=SellerB",
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "You can only access your assigned seller data"


def test_member_cannot_export_report():
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "member-a",
        "role": "user",
        "seller_name": "SellerA",
    }
    app.dependency_overrides[get_db] = lambda: object()
    client = TestClient(app)

    response = client.get(
        "/reports/export",
        headers={"Authorization": "Bearer test-token"},
    )

    assert response.status_code == 403


def test_lead_cannot_manage_team_members():
    app.dependency_overrides[verify_token] = lambda: {
        "sub": "lead-a",
        "user_id": 17,
        "role": "lead",
        "seller_name": "",
    }
    client = TestClient(app)

    response = client.get("/auth/users/17/team-members", headers={"Authorization": "Bearer test-token"})

    assert response.status_code == 403


def test_user_role_can_access_ai_partner_chat(monkeypatch):
    app.dependency_overrides[verify_token] = lambda: {"sub": "tester", "role": "user", "seller_name": "tester"}
    app.dependency_overrides[get_db] = lambda: object()
    monkeypatch.setattr(
        ai_routes,
        "chat_with_ai",
        lambda *_args, **_kwargs: {"title": "Partner", "answer": "ok"},
    )
    client = TestClient(app)

    response = client.post(
        "/ai/chat",
        headers={"Authorization": "Bearer test-token"},
        json={"message": "hello"},
    )

    assert response.status_code == 200
    assert response.json()["answer"] == "ok"


def test_register_requires_email_field():
    app.dependency_overrides[get_db] = lambda: object()
    client = TestClient(app)

    response = client.post(
        "/auth/register",
        json={"full_name": "Tester", "username": "tester", "password": "secret123"},
    )

    assert response.status_code == 422


def test_register_saves_normalized_email():
    db = FakeAuthDb()

    response = register(
        RegisterRequest(
            full_name="Tester",
            username="tester",
            email="Tester@Example.COM",
            password="secret123",
        ),
        db=db,
    )

    insert_call = next(call for call in db.executed if "INSERT INTO users" in call[0])
    assert response == {"message": "Account registered and pending admin approval"}
    assert insert_call[1]["email"] == "tester@example.com"
    assert insert_call[1]["seller_name"] is None


def test_seller_scope_is_forced_from_authenticated_user():
    payload = {"sub": "tester", "role": "user", "seller_name": "SellerA"}

    assert scoped_user_filter(payload) == "SellerA"
    assert scoped_user_filter(payload, "SellerA") == "SellerA"


def test_seller_scope_rejects_foreign_seller():
    payload = {"sub": "tester", "role": "user", "seller_name": "SellerA"}

    with pytest.raises(HTTPException) as exc:
        scoped_user_filter(payload, "SellerB")

    assert exc.value.status_code == 403


def test_admin_scope_keeps_requested_filter():
    payload = {"sub": "admin", "role": "admin", "seller_name": ""}

    assert scoped_user_filter(payload) is None
    assert scoped_user_filter(payload, "SellerB") == "SellerB"


def test_lead_is_read_only_and_has_no_direct_seller_scope():
    payload = {"sub": "lead-a", "user_id": 17, "role": "lead", "seller_name": ""}

    assert _validate_role("lead") == "lead"
    assert _validate_account_seller_assignment(object(), "lead", None, "approved") is None
    assert scoped_user_filter(payload) is None
    assert request_scope_cache_key(payload) == "lead:17"

    with pytest.raises(HTTPException) as exc:
        _validate_account_seller_assignment(object(), "lead", "SellerA", "approved")
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc:
        verify_writable(payload)
    assert exc.value.status_code == 403


class FakeShopAccessDb:
    def __init__(self, owner=None):
        self.owner = owner

    def execute(self, _statement, _params=None):
        return FakeResult((self.owner,) if self.owner is not None else None)


def test_seller_can_access_owned_shop():
    payload = {"sub": "tester", "role": "user", "seller_name": "SellerA"}

    assert require_shop_access(FakeShopAccessDb("SellerA"), payload, "ShopA") == "SellerA"


def test_seller_cannot_access_foreign_shop():
    payload = {"sub": "tester", "role": "user", "seller_name": "SellerA"}

    with pytest.raises(HTTPException) as exc:
        require_shop_access(FakeShopAccessDb("SellerB"), payload, "ShopB")

    assert exc.value.status_code == 403


def test_unassigned_seller_has_no_data_scope():
    payload = {"sub": "tester", "role": "user", "seller_name": ""}

    with pytest.raises(HTTPException) as exc:
        scoped_user_filter(payload)

    assert exc.value.status_code == 403


def test_approved_user_must_have_seller_assignment():
    with pytest.raises(HTTPException) as exc:
        _validate_account_seller_assignment(object(), "user", None, "approved")

    assert exc.value.status_code == 400
    assert exc.value.detail == "Approved seller accounts must be assigned to a seller"


class FakeSellerValidationDb:
    def __init__(self, exists):
        self.exists = exists
        self.executed = []

    def execute(self, _statement, _params=None):
        self.executed.append((str(_statement), _params or {}))
        return FakeResult((1,) if self.exists else None)


def test_approved_user_requires_existing_seller(monkeypatch):
    monkeypatch.setattr("routes.auth.ensure_rbac_schema", lambda _db: None)

    assert _validate_account_seller_assignment(
        FakeSellerValidationDb(True), "user", "SellerA", "approved"
    ) == "SellerA"

    with pytest.raises(HTTPException) as exc:
        _validate_account_seller_assignment(
            FakeSellerValidationDb(False), "user", "Missing", "approved"
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "Seller does not exist"


def test_approval_can_create_new_seller(monkeypatch):
    monkeypatch.setattr("routes.auth.ensure_rbac_schema", lambda _db: None)
    db = FakeSellerValidationDb(False)

    assert _validate_account_seller_assignment(
        db, "user", "NewSeller", "approved", create_missing=True
    ) == "NewSeller"

    insert_call = next(call for call in db.executed if "INSERT INTO sellers" in call[0])
    assert insert_call[1] == {"seller_name": "NewSeller"}


def test_admin_approval_assigns_seller_in_same_request(monkeypatch):
    admin = SimpleNamespace(id=1, username="admin")
    pending = SimpleNamespace(
        id=7,
        full_name="Pending User",
        username="pending-user",
        email="pending@example.com",
        role="user",
        seller_name=None,
        approval_status="pending",
        created_at=None,
        updated_at=None,
    )
    approved = SimpleNamespace(
        **{
            **pending.__dict__,
            "seller_name": "SellerA",
            "approval_status": "approved",
        }
    )
    target_results = iter([pending, approved])
    validation = {}

    monkeypatch.setattr("routes.auth._get_user_by_username", lambda *_args: admin)
    monkeypatch.setattr("routes.auth._get_user_by_id", lambda *_args: next(target_results))
    monkeypatch.setattr(
        "routes.auth._validate_account_seller_assignment",
        lambda _db, role, seller_name, approval_status, create_missing=False: validation.update({
            "role": role,
            "seller_name": seller_name,
            "approval_status": approval_status,
            "create_missing": create_missing,
        }) or seller_name,
    )
    monkeypatch.setattr("routes.auth.record_audit", lambda *_args, **_kwargs: None)
    db = FakeApprovalDb()

    response = update_user_approval(
        7,
        UserApprovalRequest(approval_status="approved", seller_name="SellerA"),
        payload={"sub": "admin", "role": "admin"},
        db=db,
    )

    update_call = next(call for call in db.executed if "UPDATE users" in call[0])
    assert validation == {
        "role": "user",
        "seller_name": "SellerA",
        "approval_status": "approved",
        "create_missing": True,
    }
    assert update_call[1] == {
        "id": 7,
        "approval_status": "approved",
        "seller_name": "SellerA",
    }
    assert db.commits == 1
    assert response["user"]["seller_name"] == "SellerA"
    assert response["user"]["approval_status"] == "approved"


def test_register_rejects_duplicate_email():
    db = FakeAuthDb(existing_user=SimpleNamespace(username="other", email="tester@example.com"))

    with pytest.raises(HTTPException) as exc:
        register(
            RegisterRequest(
                full_name="Tester",
                username="tester",
                email="tester@example.com",
                password="secret123",
            ),
            db=db,
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "Email already exists"


def test_login_accepts_email_and_returns_email():
    db = FakeAuthDb(
        existing_user=SimpleNamespace(
            id=1,
            full_name="Tester",
            username="tester",
            email="tester@example.com",
            role="user",
            seller_name="SellerA",
            approval_status="approved",
            password_hash=hash_password("secret123"),
        )
    )

    response = login(LoginRequest(username="tester@example.com", password="secret123"), db=db)

    assert response["username"] == "tester"
    assert response["full_name"] == "Tester"
    assert response["email"] == "tester@example.com"
    assert response["role"] == "user"
    assert response["seller_name"] == "SellerA"
    assert response["token"]


def test_login_rejects_pending_approval():
    db = FakeAuthDb(
        existing_user=SimpleNamespace(
            id=1,
            full_name="Tester",
            username="tester",
            email="tester@example.com",
            role="user",
            seller_name="SellerA",
            approval_status="pending",
            password_hash=hash_password("secret123"),
        )
    )

    with pytest.raises(HTTPException) as exc:
        login(LoginRequest(username="tester@example.com", password="secret123"), db=db)

    assert exc.value.status_code == 403


def test_forgot_password_creates_hashed_reset_token(monkeypatch):
    db = FakePasswordResetDb(
        user=SimpleNamespace(id=7, full_name="Tester", email="tester@example.com")
    )
    monkeypatch.setenv("PASSWORD_RESET_SHOW_TOKEN", "1")
    monkeypatch.setattr("routes.auth.secrets.token_urlsafe", lambda _length: "local-reset-token")
    monkeypatch.setattr("routes.auth._send_password_reset_email", lambda *_args: False)

    response = forgot_password(ForgotPasswordRequest(email="Tester@Example.COM"), db=db)

    assert response["message"]
    assert response["reset_token"] == "local-reset-token"
    assert "local-reset-token" in response["reset_url"]
    assert db.inserted_token.user_id == 7
    assert db.inserted_token.token_hash == _hash_reset_token("local-reset-token")
    assert db.inserted_token.token_hash != "local-reset-token"
    assert db.inserted_token.expires_at > utc_now_naive()


def test_forgot_password_does_not_reveal_missing_email(monkeypatch):
    db = FakePasswordResetDb()
    monkeypatch.setenv("PASSWORD_RESET_SHOW_TOKEN", "1")

    response = forgot_password(ForgotPasswordRequest(email="missing@example.com"), db=db)

    assert "message" in response
    assert db.inserted_token is None


def test_reset_password_updates_hash_and_marks_token_used():
    token = "valid-reset-token"
    db = FakePasswordResetDb(
        token_row=SimpleNamespace(
            id=3,
            user_id=7,
            token_hash=_hash_reset_token(token),
            expires_at=utc_now_naive() + timedelta(minutes=5),
            used_at=None,
        )
    )

    response = reset_password(ResetPasswordRequest(token=token, new_password="newpass123"), db=db)

    assert response == {"message": "Password reset successfully"}
    assert verify_password("newpass123", db.updated_password_hash)
    assert db.used_at is not None


def test_reset_password_rejects_expired_token():
    token = "expired-reset-token"
    db = FakePasswordResetDb(
        token_row=SimpleNamespace(
            id=3,
            user_id=7,
            token_hash=_hash_reset_token(token),
            expires_at=utc_now_naive() - timedelta(minutes=1),
            used_at=None,
        )
    )

    with pytest.raises(HTTPException) as exc:
        reset_password(ResetPasswordRequest(token=token, new_password="newpass123"), db=db)

    assert exc.value.status_code == 400
    assert db.updated_password_hash is None
