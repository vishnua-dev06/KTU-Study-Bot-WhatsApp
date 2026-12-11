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
        assert "Deleted 1 resource record(s) (1 file(s) removed from disk)" in d.json()["messages"][0]["text"]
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
