"""Slack in and out (steps 0 and 6 delivery).

Receives @-mentions and direct messages, posts replies in the same thread,
sends the early "Working on it..." reply, and handles thumbs up/down feedback.
"""
from __future__ import annotations

import os
import re
import threading
from typing import Callable, Optional

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from slackbot.understand import Pending

MENTION = re.compile(r"<@[A-Z0-9]+>")
FEEDBACK_ACTION = re.compile(r"^feedback_(up|down)$")
FEEDBACK_VALUE = re.compile(r"^([0-9a-f]{32}):(up|down)$")
EMOJI = {"up": "👍", "down": "👎"}
Handler = Callable[..., Optional[Pending]]  # (question, post, pending, user_id=, thread_id=, post_answer=)
FeedbackSink = Callable[..., None]  # (question_id, user_id, rating, thread_id=)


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


def feedback_blocks(text: str, question_id: str) -> list[dict]:
    """The answer plus thumbs up/down buttons; each button's value carries the question_id."""
    def button(rating: str) -> dict:
        return {
            "type": "button",
            "action_id": f"feedback_{rating}",
            "text": {"type": "plain_text", "text": EMOJI[rating]},
            "value": f"{question_id}:{rating}",
        }

    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
        {"type": "actions", "block_id": "feedback", "elements": [button("up"), button("down")]},
    ]


def parse_feedback_value(value: str) -> Optional[tuple[str, str]]:
    """Split a button value into (question_id, rating); None if it is malformed."""
    m = FEEDBACK_VALUE.match(value or "")
    return (m.group(1), m.group(2)) if m else None


def confirmation_blocks(blocks: list[dict], rating: str) -> list[dict]:
    """The original blocks with the buttons swapped for a short thank-you line."""
    kept = [b for b in blocks if b.get("block_id") != "feedback"]
    thanks = {"type": "context", "elements": [{"type": "mrkdwn", "text": f"{EMOJI[rating]} Thanks for the feedback"}]}
    return kept + [thanks]


def process_feedback(
    body: dict, respond: Callable[..., None], feedback: FeedbackSink,
    recorded: set[tuple[str, str]], lock: threading.Lock,
) -> None:
    """Log one thumbs click and swap the buttons for a thank-you; repeat clicks only get a quiet note."""
    parsed = parse_feedback_value((body.get("actions") or [{}])[0].get("value", ""))
    if not parsed:
        return
    question_id, rating = parsed
    user_id = body["user"]["id"]
    with lock:
        repeat = (question_id, user_id) in recorded
        recorded.add((question_id, user_id))
    if repeat:  # a double click or a click that raced the message update
        respond(text="Your feedback on this answer is already recorded.", response_type="ephemeral", replace_original=False)
        return
    message = body.get("message") or {}
    feedback(question_id, user_id, rating, thread_id=message.get("thread_ts") or message.get("ts"))
    respond(text=message.get("text", ""), blocks=confirmation_blocks(message.get("blocks") or [], rating), replace_original=True)


def build_app(handle: Handler, feedback: FeedbackSink) -> App:
    """Create the Bolt app with mention, message and feedback-button handlers.

    Clarification state is kept here, in memory, keyed by (channel, thread).
    """
    app = App(token=os.environ["SLACK_BOT_TOKEN"])
    waiting: dict[tuple[str, str], Pending] = {}
    recorded: set[tuple[str, str]] = set()  # (question_id, user_id) pairs already logged
    lock = threading.Lock()

    def run(event: dict, say) -> None:
        thread = event.get("thread_ts") or event["ts"]
        key = (event["channel"], thread)
        pending = waiting.pop(key, None)
        question = strip_mention(event.get("text", ""))
        new_pending = handle(
            question, lambda text: say(text=text, thread_ts=thread), pending,
            user_id=event.get("user"), thread_id=thread,
            post_answer=lambda text, qid: say(text=text, blocks=feedback_blocks(text, qid), thread_ts=thread),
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

    @app.action(FEEDBACK_ACTION)
    def on_feedback(ack, body, respond):
        ack()
        try:
            process_feedback(body, respond, feedback, recorded, lock)
        except Exception:  # the click is logged already; a failed message update is not worth a crash
            app.logger.warning("could not update the feedback message", exc_info=True)

    return app


def start(handle: Handler, feedback: FeedbackSink) -> None:
    """Run the app over Socket Mode."""
    SocketModeHandler(build_app(handle, feedback), os.environ["SLACK_APP_TOKEN"]).start()
