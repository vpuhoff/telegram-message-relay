import os


# Ensure imports of `utils` and `bot` succeed in tests.
os.environ.setdefault("SECRET_KEY", "test_secret_key_for_pytest")
os.environ.setdefault("BOT_TOKEN", "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi")
os.environ.setdefault("BASE_URL", "http://testserver")
