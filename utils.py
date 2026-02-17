import hmac
import hashlib
import uuid
from urllib.parse import quote

SECRET_KEY = "CHANGE_THIS_TO_A_REAL_SECRET_IN_PRODUCTION"  # In real app, load from env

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
