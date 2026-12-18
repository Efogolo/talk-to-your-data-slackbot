"""Entry point: start the Slackbot.

Loads config and starts Slack. Nothing else.
"""
from dotenv import load_dotenv


def main() -> None:
    """Load .env (it wins over the shell), rebuild dataset schemas, start Slack."""
    load_dotenv(override=True)
    from slackbot import orchestrator, reasoning, slack_app

    reasoning.rebuild_schemas()
    slack_app.start(orchestrator.handle, orchestrator.record_feedback)


if __name__ == "__main__":
    main()
