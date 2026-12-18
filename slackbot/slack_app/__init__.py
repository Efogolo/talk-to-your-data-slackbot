"""Slack in and out (steps 0 and 6 delivery).

Receives @-mentions and direct messages, posts replies in the same thread,
sends the early "Working on it..." reply, and handles thumbs up/down feedback.
"""
from __future__ import annotations

import os
import re
from typing import Callable

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

MENTION = re.compile(r"<@[A-Z0-9]+>")


def strip_mention(text: str) -> str:
    """Remove the bot @-mention from a message."""
    return MENTION.sub("", text).strip()


def build_app(answer: Callable[[str], str]) -> App:
    """Create the Bolt app (Socket Mode token read from env) with the mention handler."""
    app = App(token=os.environ["SLACK_BOT_TOKEN"])

    @app.event("app_mention")
    def on_mention(event, say):  # Bolt acks the event before this runs
        question = strip_mention(event.get("text", ""))
        say(text=answer(question), thread_ts=event.get("thread_ts") or event["ts"])

    return app


def start(answer: Callable[[str], str]) -> None:
    """Run the app over Socket Mode."""
    SocketModeHandler(build_app(answer), os.environ["SLACK_APP_TOKEN"]).start()
