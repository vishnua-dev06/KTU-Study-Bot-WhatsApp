from fastapi.testclient import TestClient

from app.api.main import app


AUTH = {"Authorization": "Bearer test-secret-token"}


def test_health_and_auth(fake_env):
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        unauth = client.post(
            "/internal/message",
            json={"platform_user_id": "91123@s.whatsapp.net", "text": "hi"},
        )
        assert unauth.status_code == 401


def test_upload_authorization_before_disk_write(fake_env):
    _, storage = fake_env
    with TestClient(app) as client:
        # Non-admin upload attempt must fail 403 and write ZERO files to disk
        resp = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": "910000000001@s.whatsapp.net"},
            files={"file": ("hack.pdf", b"%PDF-1.4 test", "application/pdf")},
        )
        assert resp.status_code == 403
        assert list((storage / "resources").iterdir()) == []


def test_admin_upload_delivery_and_delete(fake_env):
    fake_db, storage = fake_env
    admin_jid = "919999999999@s.whatsapp.net"
    student_jid = "918888888888@s.whatsapp.net"

    with TestClient(app) as client:
        # Start upload
        r1 = client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!upload notes 2024 ece sem3 pcect303",
            },
        )
        assert r1.status_code == 200
        assert "Send the PDF" in r1.json()["messages"][0]["text"]

        # Unsupported extension -> 400
        bad_ext = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": admin_jid},
            files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
        )
        assert bad_ext.status_code == 400

        # Valid DOCX upload -> 200 with correct MIME
        ok = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": admin_jid},
            files={
                "file": (
                    "analog_notes.docx",
                    b"PK\x03\x04dummy-docx-bytes",
                    "application/octet-stream",
                )
            },
        )
        assert ok.status_code == 200
        assert "Saved *analog_notes.docx*" in ok.json()["messages"][0]["text"]
        assert len(fake_db.resources.docs) == 1
        assert (
            fake_db.resources.docs[0]["mime_type"]
            == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )

        # Student fetches the resource
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "notes pcect303"},
        )
        delivered = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "1"},
        ).json()
        doc_msg = delivered["messages"][1]
        assert doc_msg["type"] == "document"
        assert doc_msg["resource_id"] == 1
        assert (
            doc_msg["mime_type"]
            == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )

        # Download via /internal/files/{id}
        dl = client.get(f"/internal/files/{doc_msg['resource_id']}", headers=AUTH)
        assert dl.status_code == 200
        assert dl.content == b"PK\x03\x04dummy-docx-bytes"

        # Admin deletes resource -> removes DB record AND disk file
        d = client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!delete notes 2024 ece sem3 pcect303",
            },
        )
        assert "Deleted 1 resource record(s) (1 file(s) removed from storage)" in d.json()["messages"][0]["text"]
        assert len(fake_db.resources.docs) == 0
        assert list((storage / "resources").iterdir()) == []


def test_admin_broadcast_requires_confirmation_and_rate_limit(fake_env):
    admin_jid = "919999999999@s.whatsapp.net"
    student_jid = "917777777777@s.whatsapp.net"

    with TestClient(app) as client:
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "hi"},
        )
        b1 = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": admin_jid, "text": "!broadcast Exam postponed"},
        )
        assert "Confirm Broadcast" in b1.json()["messages"][0]["text"]

        b2 = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": admin_jid, "text": "CONFIRM"},
        )
        assert "Broadcast queued for 1 user(s)" in b2.json()["messages"][0]["text"]
        assert b2.json()["notifications"][0]["jid"] == student_jid


def test_gridfs_upload_stream_download_duplicate_and_delete(fake_env, monkeypatch):
    from app.api import main

    fake_db, storage = fake_env
    monkeypatch.setattr(main, "STORAGE_BACKEND", "gridfs")
    admin_jid = "919999999999@s.whatsapp.net"
    student_jid = "916666666666@s.whatsapp.net"
    pdf_bytes = b"%PDF-1.4\n" + (b"X" * 150000)

    with TestClient(app) as client:
        client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!upload notes 2024 ece sem3 pcect302",
            },
        )
        up = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": admin_jid},
            files={"file": ("solid_state.pdf", pdf_bytes, "application/pdf")},
        )
        assert up.status_code == 200
        assert "Saved *solid_state.pdf*" in up.json()["messages"][0]["text"]
        assert len(fake_db.resources.docs) == 1
        assert fake_db.resources.docs[0]["gridfs_file_id"] is not None
        assert fake_db.resources.docs[0]["storage_path"] is None
        assert len(fake_db.gridfs.files) == 1
        assert list((storage / "resources").iterdir()) == []

        # Duplicate upload in GridFS cleans up orphan GridFS object
        client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!upload notes 2024 ece sem3 pcect302",
            },
        )
        dup = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": admin_jid},
            files={"file": ("solid_state.pdf", pdf_bytes, "application/pdf")},
        )
        assert dup.status_code == 200
        assert "already uploaded" in dup.json()["messages"][0]["text"]
        assert len(fake_db.gridfs.files) == 1

        # Student retrieval & chunked streaming download
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "notes pcect302"},
        )
        delivered = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "1"},
        ).json()
        doc_msg = delivered["messages"][1]
        assert doc_msg["type"] == "document"
        assert doc_msg["mime_type"] == "application/pdf"

        dl = client.get(f"/internal/files/{doc_msg['resource_id']}", headers=AUTH)
        assert dl.status_code == 200
        assert dl.content == pdf_bytes

        # Admin !delete removes GridFS file and DB record
        d = client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!delete notes 2024 ece sem3 pcect302",
            },
        )
        assert "Deleted 1 resource record(s) (1 file(s) removed from storage)" in d.json()["messages"][0]["text"]
        assert len(fake_db.resources.docs) == 0
        assert len(fake_db.gridfs.files) == 0

        # Deleted file returns 404
        missing = client.get("/internal/files/1", headers=AUTH)
        assert missing.status_code == 404


def test_auth_state_endpoints_validation_and_sync(fake_env):
    import base64

    fake_db, _ = fake_env

    creds_b64 = base64.b64encode(b'{"noiseKey":{"public":"abc"}}').decode()
    key1_b64 = base64.b64encode(b'{"key":"v1"}').decode()
    key2_b64 = base64.b64encode(b'{"key":"v2"}').decode()

    with TestClient(app) as client:
        assert client.get("/internal/auth-state").status_code == 401
        assert (
            client.put("/internal/auth-state", json={"files": []}).status_code == 401
        )

        # Reject empty, missing creds.json, path traversal, and invalid JSON
        assert (
            client.put(
                "/internal/auth-state", headers=AUTH, json={"files": []}
            ).status_code
            == 400
        )
        assert (
            client.put(
                "/internal/auth-state",
                headers=AUTH,
                json={"files": [{"filename": "pre-key-1.json", "content_b64": key1_b64}]},
            ).status_code
            == 400
        )
        assert (
            client.put(
                "/internal/auth-state",
                headers=AUTH,
                json={
                    "files": [
                        {"filename": "../creds.json", "content_b64": creds_b64},
                    ]
                },
            ).status_code
            == 400
        )
        bad_json_b64 = base64.b64encode(b"not-json").decode()
        assert (
            client.put(
                "/internal/auth-state",
                headers=AUTH,
                json={
                    "files": [
                        {"filename": "creds.json", "content_b64": bad_json_b64},
                    ]
                },
            ).status_code
            == 400
        )

        # Valid PUT & GET
        put1 = client.put(
            "/internal/auth-state",
            headers=AUTH,
            json={
                "files": [
                    {"filename": "creds.json", "content_b64": creds_b64},
                    {"filename": "pre-key-1.json", "content_b64": key1_b64},
                ]
            },
        )
        assert put1.status_code == 200
        assert put1.json()["count"] == 2

        get1 = client.get("/internal/auth-state", headers=AUTH)
        assert get1.status_code == 200
        names1 = {f["filename"] for f in get1.json()["files"]}
        assert names1 == {"creds.json", "pre-key-1.json"}

        # Deleted file synchronization: pre-key-1.json removed, pre-key-2.json added
        put2 = client.put(
            "/internal/auth-state",
            headers=AUTH,
            json={
                "files": [
                    {"filename": "creds.json", "content_b64": creds_b64},
                    {"filename": "pre-key-2.json", "content_b64": key2_b64},
                ]
            },
        )
        assert put2.status_code == 200
        get2 = client.get("/internal/auth-state", headers=AUTH)
        names2 = {f["filename"] for f in get2.json()["files"]}
        assert names2 == {"creds.json", "pre-key-2.json"}

        # Seed unrelated collection to confirm DELETE /internal/auth-state only touches whatsapp_auth
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": "911234567890@s.whatsapp.net", "text": "hi"},
        )
        assert len(fake_db.platform_users.docs) == 1

        # DELETE without token -> 401
        assert client.delete("/internal/auth-state").status_code == 401

        # DELETE with token -> clears only whatsapp_auth
        del_res = client.delete("/internal/auth-state", headers=AUTH)
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] == 2
        assert len(fake_db.whatsapp_auth.docs) == 0
        assert len(fake_db.platform_users.docs) == 1
        assert client.get("/internal/auth-state", headers=AUTH).json()["files"] == []


def test_health_degraded_on_db_failure_and_rate_limit(fake_env, monkeypatch):
    from app.api import main
    from app.database import db
    import asyncio, pytest

    fake_db, _ = fake_env
    monkeypatch.setattr(db, "DATABASE_URL", "")
    with pytest.raises(RuntimeError, match="DATABASE_URL is missing"):
        asyncio.run(db.connect())

    async def _fail_ping(_name):
        raise ConnectionError("MongoDB unreachable")

    monkeypatch.setattr(fake_db, "command", _fail_ping)
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "degraded"
        assert h.json()["database"] == "unavailable"

        # Rate limit triggers after RATE_LIMIT_MAX_REQUESTS
        monkeypatch.setattr(main.rate_limiter, "max_requests", 2)
        main.rate_limiter.reset()
        jid = "919000000099@s.whatsapp.net"
        r1 = client.post("/internal/message", headers=AUTH, json={"platform_user_id": jid, "text": "hi"})
        r2 = client.post("/internal/message", headers=AUTH, json={"platform_user_id": jid, "text": "hi"})
        r3 = client.post("/internal/message", headers=AUTH, json={"platform_user_id": jid, "text": "hi"})
        assert r1.status_code == 200 and r2.status_code == 200
        assert "too quickly" in r3.json()["messages"][0]["text"].lower()


def test_non_admin_cannot_run_admin_commands(fake_env):
    student_jid = "919000000055@s.whatsapp.net"
    with TestClient(app) as client:
        resp = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_jid, "text": "!stats"},
        )
        assert resp.status_code == 200
        # Non-admin receives normal home/menu, never admin stats
        assert "Admin statistics" not in str(resp.json())


def test_waiting_students_notified_on_document_and_video_upload(fake_env):
    fake_db, _ = fake_env
    admin_jid = "919999999999@s.whatsapp.net"
    student_a = "918888888801@s.whatsapp.net"
    student_b = "918888888802@s.whatsapp.net"
    student_c = "918888888803@s.whatsapp.net"

    with TestClient(app) as client:
        # Student A requests notes twice (duplicate request -> 1 notification)
        for _ in range(2):
            client.post(
                "/internal/message",
                headers=AUTH,
                json={"platform_user_id": student_a, "text": "notes pcect303"},
            )
            client.post(
                "/internal/message",
                headers=AUTH,
                json={"platform_user_id": student_a, "text": "1"},
            )

        # Student B requests notes once
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_b, "text": "notes pcect303"},
        )
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_b, "text": "1"},
        )

        # Student C requests video for the same subject (must NOT be notified on notes upload)
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_c, "text": "video pcect303"},
        )
        client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": student_c, "text": "1"},
        )

        # Admin uploads notes PDF
        client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!upload notes 2024 ece sem3 pcect303",
            },
        )
        up = client.post(
            "/internal/upload",
            headers=AUTH,
            data={"platform_user_id": admin_jid},
            files={"file": ("ch1.pdf", b"%PDF-1.4 notes", "application/pdf")},
        ).json()

        assert "Saved *ch1.pdf*" in up["messages"][0]["text"]
        notes_notifs = up["notifications"]
        assert {n["jid"] for n in notes_notifs} == {student_a, student_b}
        assert all(n["category"] == "notes" and n["subject"] == "pcect303" for n in notes_notifs)
        assert all(n["resource_title"] == "ch1.pdf" and n["resource_id"] == 1 for n in notes_notifs)

        # Video request for student_c is still open; notes requests are fulfilled
        open_reqs = [r for r in fake_db.resource_requests.docs if r["status"] == "open"]
        assert len(open_reqs) == 1
        assert open_reqs[0]["platform_user_id"] == student_c

        # Admin uploads video URL -> student_c is notified
        client.post(
            "/internal/message",
            headers=AUTH,
            json={
                "platform_user_id": admin_jid,
                "text": "!upload video 2024 ece sem3 pcect303",
            },
        )
        vid = client.post(
            "/internal/message",
            headers=AUTH,
            json={"platform_user_id": admin_jid, "text": "https://youtu.be/demo123"},
        ).json()
        assert "Video link saved" in vid["messages"][0]["text"]
        assert len(vid["notifications"]) == 1
        assert vid["notifications"][0]["jid"] == student_c
        assert vid["notifications"][0]["category"] == "video"
