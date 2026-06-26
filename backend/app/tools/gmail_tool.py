import asyncio

import structlog

from app.integrations.gmail_client import GmailClient

logger = structlog.get_logger()


class GmailTool:
    """Async wrapper around GmailClient for use in workflows and future agent tool calls."""

    def __init__(self, client: GmailClient):
        self.client = client

    async def get_unread_emails(
        self, max_results: int = 10, newer_than_days: int = 2
    ) -> list[dict]:
        return await asyncio.to_thread(
            self.client.get_unread_emails,
            max_results=max_results,
            newer_than_days=newer_than_days,
        )

    async def send_reply(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: str,
        cc: str | None = None,
        in_reply_to: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self.client.send_reply,
            to=to,
            subject=subject,
            body=body,
            thread_id=thread_id,
            cc=cc,
            in_reply_to=in_reply_to,
        )

    async def mark_as_read(self, message_id: str) -> None:
        await asyncio.to_thread(self.client.mark_as_read, message_id)
