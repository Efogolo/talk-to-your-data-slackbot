"""Slack in and out (steps 0 and 6 delivery).

Receives @-mentions and direct messages, posts replies in the same thread,
sends the early "Working on it..." reply, and handles thumbs up/down feedback.
"""
from __future__ import annotations

import os
import re
from typing import Callable, Optional

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from slackbot.understand import Pending

MENTION = re.compile(r"<@[A-Z0-9]+>")
Handler = Callable[..., Optional[Pending]]  # (question, post, pending, user_id=, thread_id=)


def strip_mention(text: str) -> str:
    """Remove the bot @-mention from a message."""
    return MENTION.sub("", text).strip()


def should_handle_message(event: dict, waiting: bool) -> bool:
    """True for a plain DM, or a thread reply that answers a clarifying question.

    Bot messages, edits/other subtypes and anything containing a mention are left
    out; mentions belong to app_mention so a message never runs the pipeline twice.
    """
    if event.get("bot_id") or event.get("subtype"):
        return False
    if MENTION.search(event.get("text", "")):
        return False
    return event.get("channel_type") == "im" or waiting


def build_app(handle: Handler) -> App:
    """Create the Bolt app with mention and message handlers.

    Clarification state is kept here, in memory, keyed by (channel, thread).
    """
    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    waiting: dict[tuple[str, str], Pending] = {}

    def run(event: dict, say) -> None:
        thread = event.get("thread_ts") or event["ts"]
        key = (event["channel"], thread)
        pending = waiting.pop(key, None)
        question = strip_mention(event.get("text", ""))
        new_pending = handle(
            question, lambda text: say(text=text, thread_ts=thread), pending,
            user_id=event.get("user"), thread_id=thread,
        )
        if new_pending:
            waiting[key] = new_pending

    @app.event("app_mention")
    def on_mention(event, say):  # Bolt acks the event before this runs
        run(event, say)

    @app.event("message")
    def on_message(event, say):
        key = (event.get("channel"), event.get("thread_ts") or event.get("ts"))
        if should_handle_message(event, key in waiting):
            run(event, say)

    return app


def start(handle: Handler) -> None:
    """Run the app over Socket Mode."""
    SocketModeHandler(build_app(handle), os.environ["SLACK_APP_TOKEN"]).start()
