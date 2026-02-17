import hmac
import hashlib
import uuid
import base64
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv

load_dotenv()

_DEFAULT_SECRET_PLACEHOLDER = "CHANGE_THIS_TO_A_REAL_SECRET_IN_PRODUCTION"

def _load_secret_key_or_fail() -> str:
    secret = os.getenv("SECRET_KEY", "").strip()
    if not secret or secret == _DEFAULT_SECRET_PLACEHOLDER:
        raise RuntimeError(
            "SECRET_KEY is missing or insecure. "
            "Set a strong SECRET_KEY in .env before starting the app."
        )
    return secret

SECRET_KEY = _load_secret_key_or_fail()

def sign_data(data: str) -> str:
    """Generate HMAC-SHA256 signature."""
    return hmac.new(
        SECRET_KEY.encode(),
        data.encode(),
        hashlib.sha256
    ).hexdigest()

def verify_chat_link(chat_id: int, thread_id: str, hash_value: str) -> bool:
    """Verify if the hash matches the chat_id and thread_id."""
    expected = sign_data(f"{chat_id}:{thread_id}")
    # Use compare_digest to prevent timing attacks
    return hmac.compare_digest(expected, hash_value)

def generate_chat_link(base_url: str, chat_id: int, thread_id: str) -> str:
    """Generate a signed link for the user."""
    hash_value = sign_data(f"{chat_id}:{thread_id}")
    return f"{base_url}/chat/{chat_id}/{thread_id}/{hash_value}"

def generate_session_id() -> str:
    return str(uuid.uuid4())

def generate_thread_secret_b64() -> str:
    """Generate URL-safe base64-encoded 32-byte key for AES-GCM."""
    key = AESGCM.generate_key(bit_length=256)
    return base64.urlsafe_b64encode(key).decode("ascii").rstrip("=")

def build_chat_link_with_fragment(base_url: str, chat_id: int, thread_id: str, secret_b64: str) -> str:
    """Generate signed chat link with client key in hash fragment."""
    return f"{generate_chat_link(base_url, chat_id, thread_id)}#{secret_b64}"

def _urlsafe_b64_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)

def _urlsafe_b64_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

def encrypt_text_for_browser(plaintext: str, secret_b64: str) -> str:
    """Encrypt plaintext with AES-GCM and return transport envelope."""
    key = _urlsafe_b64_decode(secret_b64)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return f"enc:v1:{_urlsafe_b64_encode(nonce)}:{_urlsafe_b64_encode(ciphertext)}"

def decrypt_text_from_browser(payload: str, secret_b64: str) -> str:
    """Decrypt transport envelope from browser and return plaintext."""
    prefix = "enc:v1:"
    if not payload.startswith(prefix):
        raise ValueError("Invalid encrypted payload format")
    parts = payload.split(":", 3)
    if len(parts) != 4:
        raise ValueError("Invalid encrypted payload structure")
    nonce = _urlsafe_b64_decode(parts[2])
    ciphertext = _urlsafe_b64_decode(parts[3])
    key = _urlsafe_b64_decode(secret_b64)
    plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
    return plaintext.decode("utf-8")
