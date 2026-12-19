

"""The one place the eval touches your bot."""

from slackbot.orchestrator import handle


def ask_bot(question: str) -> str:
    replies: list[str] = []
    handle(question, post=replies.append, user_id="eval", thread_id="eval")
    return "\n".join(replies)