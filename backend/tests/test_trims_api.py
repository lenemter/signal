from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.main import app


def _auth_headers(client: TestClient, email: str = "trim_user@example.com") -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Trim User"},
    )
    assert reg.status_code in (200, 201), reg.text
    tok = client.post(
        "/api/auth/token",
        data={"username": email, "password": "StrongPassword123!"},
    )
    assert tok.status_code == 200, tok.text
    access_token = tok.json()["access_token"]
    return {"Authorization": f"Bearer {access_token}"}


def test_trims_require_auth(client: TestClient):
    assert client.get("/api/trims").status_code == 401
    assert client.put("/api/trims/vk/1", json={"start": 5, "end": 30}).status_code == 401
    assert client.delete("/api/trims/vk/1").status_code == 401


def test_trims_crud_validation_and_isolation(client: TestClient):
    headers_a = _auth_headers(client, "trim_a@example.com")
    headers_b = _auth_headers(client, "trim_b@example.com")

    # Invalid ranges, NaN/Infinity, whitespace refs, and oversized identifiers are rejected
    assert client.put("/api/trims/yandex/10:20", json={"start": -1, "end": 10}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/yandex/10:20", json={"start": 20, "end": 20}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/yandex/10:20", json={"start": 25, "end": 20}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/yandex/10:20", json={"start": 0, "end": "Infinity"}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/yandex/10:20", json={"start": 0, "end": "-Infinity"}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/yandex/10:20", json={"start": "NaN", "end": 10}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/%20%20/10", json={"start": 0, "end": 10}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/vk/%20%20", json={"start": 0, "end": 10}, headers=headers_a).status_code == 422
    assert client.delete("/api/trims/%20%20/10", headers=headers_a).status_code == 422
    assert client.put(f"/api/trims/{'a' * 51}/10", json={"start": 0, "end": 10}, headers=headers_a).status_code == 422
    assert client.put(f"/api/trims/vk/{'b' * 256}", json={"start": 0, "end": 10}, headers=headers_a).status_code == 422
    assert client.put("/api/trims/unknown/10", json={"start": 0, "end": 10}, headers=headers_a).status_code == 422

    # Boundary start=0 is accepted
    zero_res = client.put("/api/trims/vk/zero_1", json={"start": 0, "end": 42.5}, headers=headers_a)
    assert zero_res.status_code == 200, zero_res.text
    assert zero_res.json()["start"] == 0.0
    assert zero_res.json()["end"] == 42.5

    # Create trim
    create_res = client.put(
        "/api/trims/YANDEX/10:20",
        json={"start": 12.5, "end": 95.25},
        headers=headers_a,
    )
    assert create_res.status_code == 200, create_res.text
    created = create_res.json()
    assert created["track_key"] == "yandex:10:20"
    assert created["service"] == "yandex"
    assert created["service_id"] == "10:20"
    assert created["start"] == 12.5
    assert created["end"] == 95.25

    # Ordering: most recently updated/created comes first; updating zero_1 moves it to the top
    list_before_update = client.get("/api/trims", headers=headers_a).json()
    assert [item["track_key"] for item in list_before_update] == ["yandex:10:20", "vk:zero_1"]

    update_zero = client.put("/api/trims/vk/zero_1", json={"start": 0, "end": 30}, headers=headers_a)
    assert update_zero.status_code == 200
    list_after_zero_update = client.get("/api/trims", headers=headers_a).json()
    assert [item["track_key"] for item in list_after_zero_update] == ["vk:zero_1", "yandex:10:20"]

    # Upsert updates existing row without duplicates
    update_res = client.put(
        "/api/trims/yandex/10:20",
        json={"start": 15.0, "end": 80.0},
        headers=headers_a,
    )
    assert update_res.status_code == 200
    assert update_res.json()["start"] == 15.0
    assert update_res.json()["end"] == 80.0

    list_a = client.get("/api/trims", headers=headers_a)
    assert list_a.status_code == 200
    assert [item["track_key"] for item in list_a.json()] == ["yandex:10:20", "vk:zero_1"]

    # Isolation between users
    assert client.get("/api/trims", headers=headers_b).json() == []

    # Delete is idempotent
    assert client.delete("/api/trims/yandex/10:20", headers=headers_a).status_code == 204
    assert client.delete("/api/trims/yandex/10:20", headers=headers_a).status_code == 204
    assert [item["track_key"] for item in client.get("/api/trims", headers=headers_a).json()] == ["vk:zero_1"]


def test_trims_concurrent_put_recovers_from_integrity_error(client: TestClient):
    headers = _auth_headers(client, "trim_race@example.com")

    # Seed row so rollback + re-select finds the winner row
    seed_res = client.put("/api/trims/vk/race_1", json={"start": 1, "end": 20}, headers=headers)
    assert seed_res.status_code == 200

    # Simulate the first SELECT on user_track_trims seeing None (concurrent insert race)
    # and INSERT raising IntegrityError
    real_override = app.dependency_overrides[get_db]

    class _EmptyResult:
        def first(self):
            return None

    async def racing_db():
        async for session in real_override():
            orig_exec = session.exec
            orig_commit = session.commit
            trim_exec_calls = 0
            commit_calls = 0

            async def wrapped_exec(statement, *args, _orig_exec=orig_exec, **kwargs):
                nonlocal trim_exec_calls
                if "user_track_trims" in str(statement):
                    trim_exec_calls += 1
                    if trim_exec_calls == 1:
                        return _EmptyResult()
                return await _orig_exec(statement, *args, **kwargs)

            async def wrapped_commit(_orig_commit=orig_commit):
                nonlocal commit_calls
                commit_calls += 1
                if commit_calls == 1:
                    raise IntegrityError("INSERT", {}, Exception("unique constraint"))
                return await _orig_commit()

            with (
                patch.object(session, "exec", side_effect=wrapped_exec),
                patch.object(session, "commit", side_effect=wrapped_commit),
            ):
                yield session

    app.dependency_overrides[get_db] = racing_db
    try:
        res = client.put("/api/trims/vk/race_1", json={"start": 5, "end": 45}, headers=headers)
    finally:
        app.dependency_overrides[get_db] = real_override

    assert res.status_code == 200, res.text
    assert res.json()["start"] == 5.0
    assert res.json()["end"] == 45.0


def test_deleting_upload_cleans_up_local_trim(client: TestClient):
    headers = _auth_headers(client, "trim_upload@example.com")

    upload_res = client.post(
        "/api/uploads",
        files={"file": ("sample.mp3", b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 64, "audio/mpeg")},
        headers=headers,
    )
    assert upload_res.status_code == 201, upload_res.text
    upload_id = upload_res.json()["id"]

    trim_res = client.put(
        f"/api/trims/local/{upload_id}",
        json={"start": 2, "end": 12},
        headers=headers,
    )
    assert trim_res.status_code == 200
    assert len(client.get("/api/trims", headers=headers).json()) == 1

    del_res = client.delete(f"/api/uploads/{upload_id}", headers=headers)
    assert del_res.status_code == 204
    assert client.get("/api/trims", headers=headers).json() == []
