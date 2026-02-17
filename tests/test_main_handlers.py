import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import main
from database import Direction, MessageModel
from starlette.requests import Request
from utils import encrypt_text_for_browser, generate_thread_secret_b64, sign_data


def _make_request_with_cookies(cookies: dict[str, str] | None = None) -> Request:
    headers = []
    if cookies:
        cookie_value = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_value.encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": headers,
        "client": ("testclient", 123),
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_send_message_decrypts_payload_and_forwards_plaintext(monkeypatch):
    chat_id = 42
    thread_id = "thread-test-1"
    hash_val = sign_data(f"{chat_id}:{thread_id}")
    secret = generate_thread_secret_b64()
    encrypted_payload = encrypt_text_for_browser("hello from web", secret)
    session_key = f"chat_session_{thread_id}"

    add_message_mock = AsyncMock()
    send_tg_mock = AsyncMock()

    monkeypatch.setattr(main, "get_thread_secret", AsyncMock(return_value=secret))
    monkeypatch.setattr(main, "add_message", add_message_mock)
    monkeypatch.setattr(main, "send_telegram_message", send_tg_mock)

    request = _make_request_with_cookies({session_key: "session-1"})
    form = main.MessageForm(text=encrypted_payload)

    result = asyncio.run(main.send_message(chat_id, thread_id, hash_val, form, request))

    assert add_message_mock.await_count == 1
    assert send_tg_mock.await_count == 1
    assert add_message_mock.await_args.args[4] == "hello from web"
    assert send_tg_mock.await_args.args[1] == "hello from web"
    assert "FireEvent" in str([item.model_dump() for item in result])


def test_send_message_returns_error_for_invalid_encrypted_payload(monkeypatch):
    chat_id = 7
    thread_id = "thread-test-2"
    hash_val = sign_data(f"{chat_id}:{thread_id}")
    secret = generate_thread_secret_b64()
    session_key = f"chat_session_{thread_id}"

    monkeypatch.setattr(main, "get_thread_secret", AsyncMock(return_value=secret))
    monkeypatch.setattr(main, "add_message", AsyncMock())
    monkeypatch.setattr(main, "send_telegram_message", AsyncMock())

    request = _make_request_with_cookies({session_key: "session-2"})
    form = main.MessageForm(text="not-encrypted")
    result = asyncio.run(main.send_message(chat_id, thread_id, hash_val, form, request))

    serialized = str([item.model_dump() for item in result])
    assert "Failed to decrypt message." in serialized


def test_chat_interface_without_cookie_returns_start_page():
    chat_id = 55
    thread_id = "thread-test-3"
    hash_val = sign_data(f"{chat_id}:{thread_id}")
    request = _make_request_with_cookies()

    result = asyncio.run(main.chat_interface(chat_id, thread_id, hash_val, request))
    serialized = str([item.model_dump() for item in result])

    assert "Welcome to Anonymous Chat" in serialized
    assert "/init" in serialized


def test_chat_interface_encrypts_messages_for_browser(monkeypatch):
    chat_id = 99
    thread_id = "thread-test-4"
    hash_val = sign_data(f"{chat_id}:{thread_id}")
    secret = generate_thread_secret_b64()
    session_key = f"chat_session_{thread_id}"

    message = MessageModel(
        id=1,
        session_id="session-4",
        chat_id=chat_id,
        thread_id=thread_id,
        direction=Direction.TG_TO_WEB,
        text="plaintext in db",
        created_at=datetime.now(UTC),
    )

    monkeypatch.setattr(main, "get_thread_secret", AsyncMock(return_value=secret))
    monkeypatch.setattr(main, "get_messages", AsyncMock(return_value=[message]))

    request = _make_request_with_cookies({session_key: "session-4"})
    result = asyncio.run(main.chat_interface(chat_id, thread_id, hash_val, request))
    serialized = str([item.model_dump() for item in result])

    assert "enc:v1:" in serialized
    assert "plaintext in db" not in serialized
