"""Secret redaction shared by reasoning (errors) and the event log."""
from __future__ import annotations

import os
import re

SECRET_ENV_VARS = ("DB_PASS", "OPENAI_API_KEY", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN")
TOKEN_SHAPES = re.compile(r"xox[a-z]-[A-Za-z0-9-]+|xapp-[A-Za-z0-9-]+|sk-[A-Za-z0-9_-]{16,}")


def scrub(text: str) -> str:
    """Replace secret env values and token-shaped strings with ***."""
    for var in SECRET_ENV_VARS:
        secret = os.environ.get(var)
        if secret:
            text = text.replace(secret, "***")
    return TOKEN_SHAPES.sub("***", text)
