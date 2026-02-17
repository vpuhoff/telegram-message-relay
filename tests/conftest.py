import os


# Ensure imports of `utils` and `bot` succeed in tests.
os.environ["SECRET_KEY"] = "test_secret_key_for_pytest"
os.environ["BOT_TOKEN"] = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"
os.environ["BASE_URL"] = "http://testserver"
