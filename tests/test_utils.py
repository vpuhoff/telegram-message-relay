import pytest

from utils import (
    _DEFAULT_SECRET_PLACEHOLDER,
    _load_secret_key_or_fail,
    decrypt_text_from_browser,
    encrypt_text_for_browser,
    generate_chat_link,
    generate_thread_secret_b64,
    sign_data,
    verify_chat_link,
)


def test_sign_and_verify_chat_link():
    chat_id = 101
    thread_id = "thread-abc"
    hash_value = sign_data(f"{chat_id}:{thread_id}")

    assert verify_chat_link(chat_id, thread_id, hash_value) is True
    assert verify_chat_link(chat_id, "other-thread", hash_value) is False

    link = generate_chat_link("https://example.com", chat_id, thread_id)
    assert link.startswith("https://example.com/chat/101/thread-abc/")


def test_encrypt_decrypt_roundtrip():
    secret = generate_thread_secret_b64()
    plaintext = "hello secure world"

    payload = encrypt_text_for_browser(plaintext, secret)
    assert payload.startswith("enc:v1:")

    decrypted = decrypt_text_from_browser(payload, secret)
    assert decrypted == plaintext


def test_fail_fast_secret_loader(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        _load_secret_key_or_fail()

    monkeypatch.setenv("SECRET_KEY", _DEFAULT_SECRET_PLACEHOLDER)
    with pytest.raises(RuntimeError):
        _load_secret_key_or_fail()

    monkeypatch.setenv("SECRET_KEY", "really-strong-secret")
    assert _load_secret_key_or_fail() == "really-strong-secret"
