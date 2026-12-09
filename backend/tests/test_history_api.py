from fastapi.testclient import TestClient


def _auth_headers(client: TestClient, email: str = "history_user@example.com") -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "History User"},
    )
    assert reg.status_code in (200, 201), reg.text
    tok = client.post(
        "/api/auth/token",
        data={"username": email, "password": "StrongPassword123!"},
    )
    assert tok.status_code == 200, tok.text
    access_token = tok.json()["access_token"]
    return {"Authorization": f"Bearer {access_token}"}


def test_history_requires_auth(client: TestClient):
    assert client.get("/api/history/tracks").status_code == 401
    assert client.post("/api/history/tracks", json={"service": "vk", "service_id": "1"}).status_code == 401
    assert client.get("/api/history/playlists").status_code == 401
    assert client.post("/api/history/playlists", json={"playlist_id": "liked"}).status_code == 401


def test_listening_history_dedup_order_and_cap(client: TestClient):
    headers = _auth_headers(client)

    # Record 105 tracks; oldest 5 should be trimmed and newest should come first
    for i in range(1, 106):
        res = client.post(
            "/api/history/tracks",
            json={
                "service": "vk",
                "service_id": f"t_{i}",
                "title": f"Track {i}",
                "artist": f"Artist {i}",
                "duration": 180,
            },
            headers=headers,
        )
        assert res.status_code == 204, res.text

    list_res = client.get("/api/history/tracks", headers=headers)
    assert list_res.status_code == 200
    items = list_res.json()
    assert len(items) == 100
    assert items[0]["service_id"] == "t_105"
    assert items[-1]["service_id"] == "t_6"

    # Re-playing an existing track moves it to the top without creating a duplicate
    replay_res = client.post(
        "/api/history/tracks",
        json={
            "service": "vk",
            "service_id": "t_10",
            "title": "Track 10 Updated",
            "artist": "Artist 10",
            "duration": 180,
        },
        headers=headers,
    )
    assert replay_res.status_code == 204

    items_after = client.get("/api/history/tracks", headers=headers).json()
    assert len(items_after) == 100
    assert items_after[0]["service_id"] == "t_10"
    assert items_after[0]["title"] == "Track 10 Updated"
    assert sum(1 for item in items_after if item["service_id"] == "t_10") == 1


def test_playlist_plays_upsert_and_isolation(client: TestClient):
    headers_a = _auth_headers(client, "hist_a@example.com")
    headers_b = _auth_headers(client, "hist_b@example.com")

    res1 = client.post("/api/history/playlists", json={"playlist_id": "liked"}, headers=headers_a)
    assert res1.status_code == 200
    t1 = res1.json()["played_at"]

    res2 = client.post("/api/history/playlists", json={"playlist_id": "user:42"}, headers=headers_a)
    assert res2.status_code == 200

    res3 = client.post("/api/history/playlists", json={"playlist_id": "liked"}, headers=headers_a)
    assert res3.status_code == 200
    assert res3.json()["played_at"] >= t1

    plays_a = client.get("/api/history/playlists", headers=headers_a).json()
    assert [p["playlist_id"] for p in plays_a] == ["liked", "user:42"]

    # User B should not see User A's history or playlist plays
    assert client.get("/api/history/playlists", headers=headers_b).json() == []
    assert client.get("/api/history/tracks", headers=headers_b).json() == []


def test_delete_history_track_and_clear(client: TestClient):
    headers = _auth_headers(client, "hist_del@example.com")

    for sid in ("t1", "t2", "t3"):
        res = client.post(
            "/api/history/tracks",
            json={"service": "youtube", "service_id": sid, "title": f"Song {sid}", "artist": "Art", "duration": 120},
            headers=headers,
        )
        assert res.status_code == 204
        fb = client.post(
            "/api/recommendations/feedback",
            json={"service": "youtube", "service_id": sid, "action": "play_complete", "title": f"Song {sid}", "artist": "Art"},
            headers=headers,
        )
        assert fb.status_code == 200

    del_one = client.delete("/api/history/tracks/youtube/t2", headers=headers)
    assert del_one.status_code == 204

    remaining = [t["service_id"] for t in client.get("/api/history/tracks", headers=headers).json()]
    assert remaining == ["t3", "t1"]

    clear_all = client.delete("/api/history/tracks", headers=headers)
    assert clear_all.status_code == 204
    assert client.get("/api/history/tracks", headers=headers).json() == []
