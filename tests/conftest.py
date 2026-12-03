"""Test-wide guard: the test suite never sends real email, whatever .env says.

The three settings are blanked in os.environ before anything imports foreman.config, so load_dotenv (which never
overrides a variable that is already set) leaves them empty, here and in any subprocess a test starts. Tests that
exercise real_mail set them back on with monkeypatch and fake SMTP/IMAP servers.
"""

import os

for _k in ("FOREMAN_REAL_EMAIL_TO", "FOREMAN_SMTP_USER", "FOREMAN_SMTP_PASSWORD"):
    os.environ[_k] = ""
