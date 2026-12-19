"""Account identity helpers shared by setup and the config flow."""
from __future__ import annotations


def normalize_email(email: str) -> str:
    """SpaNET logins are email addresses; compare them case-insensitively."""
    return email.strip().lower()
