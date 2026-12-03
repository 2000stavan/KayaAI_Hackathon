"""Test-wide guard: the test suite never sends real email and never calls a real model, whatever .env says.

The three settings are blanked in os.environ before anything imports foreman.config, so load_dotenv (which never
overrides a variable that is already set) leaves them empty, here and in any subprocess a test starts. Tests that
exercise real_mail set them back on with monkeypatch and fake SMTP/IMAP servers.
"""

import os

for _k in ("FOREMAN_REAL_EMAIL_TO", "FOREMAN_SMTP_USER", "FOREMAN_SMTP_PASSWORD",
           "XAI_API_KEY", "FOREMAN_API_KEY"):   # no keys: tests use the fake model only
    os.environ[_k] = ""
# The default provider settings, so a .env pointing at OpenRouter (or anything else) can't change test behaviour.
os.environ.update(FOREMAN_PROVIDER="xai", FOREMAN_MODEL="grok-4.7", FOREMAN_BASE_URL="https://api.x.ai/v1")
