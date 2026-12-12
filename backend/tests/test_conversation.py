import asyncio
from datetime import datetime, timedelta, timezone

from app.services.chatbot import process_message


def run(coro):
    return asyncio.run(coro)


def _msg_text(msg: dict) -> str:
    if msg["type"] == "poll":
        return f"{msg.get('title', '')}\n{msg.get('fallback_text', '')}"
    return msg.get("text", "")


def test_full_student_navigation_and_missing_request(fake_env):
    fake_db, _ = fake_env
    jid = "919876543210@s.whatsapp.net"

    r1 = run(process_message(jid, "Student A", "Hi", message_id="m1"))
    assert r1["messages"][0]["type"] == "poll"
    assert "KTU Study Bot" in _msg_text(r1["messages"][0])

    r2 = run(process_message(jid, "Student A", "1", message_id="m2"))
    assert r2["messages"][0]["type"] == "poll"
    assert "Select KTU Scheme" in _msg_text(r2["messages"][0])

    r3 = run(process_message(jid, "Student A", "2024", message_id="m3"))
    assert r3["messages"][0]["type"] == "poll"
    assert "Select Semester" in _msg_text(r3["messages"][0])

    r4 = run(process_message(jid, "Student A", "Semester 3", message_id="m4"))
    assert r4["messages"][0]["type"] == "poll"
    assert "Select Branch" in _msg_text(r4["messages"][0])

    r5 = run(process_message(jid, "Student A", "ECE", message_id="m5"))
    assert r5["messages"][0]["type"] == "poll"
    assert "ECE" in _msg_text(r5["messages"][0])

    # Select by number (typed fallback)
    r6 = run(process_message(jid, "Student A", "3", message_id="m6"))
    assert r6["messages"][0]["type"] == "poll"
    assert "PCECT303" in _msg_text(r6["messages"][0])
    assert "Analog Circuits" in _msg_text(r6["messages"][0])

    # Choose Notes (none uploaded -> records request & notifies admin)
    r7 = run(process_message(jid, "Student A", "1", message_id="m7"))
    assert "No NOTES resource is available" in r7["messages"][0]["text"]
    assert len(fake_db.resource_requests.docs) == 1
    assert r7["notifications"][0]["jid"] == "919999999999@s.whatsapp.net"


def test_back_home_help_and_invalid_inputs(fake_env):
    jid = "919111111111@s.whatsapp.net"
    run(process_message(jid, "S", "Hello"))
    run(process_message(jid, "S", "1"))
    bad_scheme = run(process_message(jid, "S", "2010"))
    assert "valid scheme" in bad_scheme["messages"][0]["text"].lower()

    run(process_message(jid, "S", "1"))  # 2024
    back_to_scheme = run(process_message(jid, "S", "back"))
    assert back_to_scheme["messages"][0]["type"] == "poll"
    assert "Select KTU Scheme" in _msg_text(back_to_scheme["messages"][0])

    help_resp = run(process_message(jid, "S", "help"))
    assert "How to use KTU Study Bot" in help_resp["messages"][0]["text"]

    home_resp = run(process_message(jid, "S", "menu"))
    assert home_resp["messages"][0]["type"] == "poll"
    assert "KTU Study Bot" in _msg_text(home_resp["messages"][0])


def test_search_and_notes_shortcuts(fake_env):
    jid = "919222222222@s.whatsapp.net"
    res = run(process_message(jid, "S", "search network theory"))
    assert res["messages"][0]["type"] == "poll"
    assert "PCECT205" in _msg_text(res["messages"][0])

    # Pick result 1 -> prompts scheme poll
    pick = run(process_message(jid, "S", "1"))
    assert pick["messages"][0]["type"] == "poll"
    assert "Select KTU Scheme" in _msg_text(pick["messages"][0])

    # Pick scheme -> goes to category poll
    cat = run(process_message(jid, "S", "1"))
    assert cat["messages"][0]["type"] == "poll"
    assert "Choose Resource" in _msg_text(cat["messages"][0])

    # Direct shortcut with multiple matches: notes pcect205 -> pick 1 -> scheme
    run(process_message(jid, "S", "menu"))
    shortcut = run(process_message(jid, "S", "notes pcect205"))
    assert shortcut["messages"][0]["type"] == "poll"
    assert "Search Results" in _msg_text(shortcut["messages"][0])
    picked_shortcut = run(process_message(jid, "S", "1"))
    assert "Select KTU Scheme" in _msg_text(picked_shortcut["messages"][0])

    # Direct shortcut with single match: notes pcect303 -> immediate scheme
    run(process_message(jid, "S", "menu"))
    single = run(process_message(jid, "S", "notes pcect303"))
    assert single["messages"][0]["type"] == "poll"
    assert "Select KTU Scheme" in _msg_text(single["messages"][0])


def test_subject_menu_chunks_over_12_options(fake_env):
    jid = "919444444444@s.whatsapp.net"
    run(process_message(jid, "S", "Hi"))
    run(process_message(jid, "S", "1"))
    run(process_message(jid, "S", "2024"))
    run(process_message(jid, "S", "4"))  # sem4
    resp = run(process_message(jid, "S", "ece"))  # 14 subjects + Back = 15 options
    assert len(resp["messages"]) == 2
    assert resp["messages"][0]["type"] == "poll"
    assert resp["messages"][1]["type"] == "poll"
    assert "(Part 1/2)" in resp["messages"][0]["title"]
    assert "(Part 2/2)" in resp["messages"][1]["title"]
    assert len(resp["messages"][0]["options"]) == 12
    assert len(resp["messages"][1]["options"]) == 3
    assert resp["messages"][1]["options"][-1]["value"] == "back"


def test_duplicate_message_id_and_session_expiry(fake_env):
    fake_db, _ = fake_env
    jid = "919333333333@s.whatsapp.net"

    first = run(process_message(jid, "S", "Hi", message_id="dup-1"))
    assert len(first["messages"]) == 1

    second = run(process_message(jid, "S", "Hi", message_id="dup-1"))
    assert second["duplicate"] is True
    assert second["messages"] == []

    # Simulate stale session (> 24h)
    run(process_message(jid, "S", "1", message_id="m-step"))
    fake_db.conversations.docs[0]["updated_at"] = datetime.now(timezone.utc) - timedelta(
        hours=30
    )
    expired_resp = run(process_message(jid, "S", "1", message_id="m-after"))
    assert "timed out" in expired_resp["messages"][0]["text"].lower()
