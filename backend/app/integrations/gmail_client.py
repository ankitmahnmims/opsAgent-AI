import base64
import html
import os
import re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import structlog
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = structlog.get_logger()

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]


class GmailAuthError(Exception):
    pass


class GmailClient:
    def __init__(self, credentials_path: str, token_path: str):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self._service = None

    def is_authenticated(self) -> bool:
        return os.path.exists(self.token_path)

    def _get_credentials(self) -> Credentials:
        if not os.path.exists(self.token_path):
            raise GmailAuthError(
                f"Gmail token not found at {self.token_path}. "
                "Run: docker compose run --rm --no-deps app python scripts/gmail_auth.py"
            )

        creds = Credentials.from_authorized_user_file(self.token_path, GMAIL_SCOPES)

        if creds.expired and creds.refresh_token:
            logger.info("gmail_token_refreshing")
            creds.refresh(Request())
            with open(self.token_path, "w") as f:
                f.write(creds.to_json())
            logger.info("gmail_token_refreshed")

        if not creds.valid:
            raise GmailAuthError("Gmail credentials are invalid. Re-run the auth script.")

        return creds

    def _get_service(self):
        if self._service is None:
            creds = self._get_credentials()
            self._service = build("gmail", "v1", credentials=creds)
        return self._service

    def get_unread_emails(
        self, mailbox: str = "me", max_results: int = 10, newer_than_days: int = 2
    ) -> list[dict]:
        service = self._get_service()
        try:
            result = service.users().messages().list(
                userId=mailbox,
                labelIds=["INBOX", "UNREAD"],
                q=f"newer_than:{newer_than_days}d",
                maxResults=max_results,
            ).execute()

            messages = result.get("messages", [])
            emails = []
            for msg in messages:
                parsed = self._parse_message(service, mailbox, msg["id"])
                if parsed:
                    emails.append(parsed)

            return emails
        except HttpError as e:
            logger.error("gmail_list_failed", error=str(e))
            raise

    def _parse_message(self, service, mailbox: str, message_id: str) -> dict | None:
        try:
            msg = service.users().messages().get(
                userId=mailbox,
                id=message_id,
                format="full",
            ).execute()

            # Build case-insensitive headers dict — Gmail API capitalisation varies
            headers = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}
            raw_body = self._extract_body(msg["payload"])
            clean_body = self._clean_body(raw_body)

            return {
                "message_id": message_id,
                "thread_id": msg["threadId"],
                "internet_message_id": headers.get("message-id", ""),
                "from": headers.get("from", ""),
                "to": headers.get("to", ""),
                "cc": headers.get("cc", ""),
                "subject": headers.get("subject", "(no subject)"),
                "body": clean_body,
                "raw_body": raw_body,
            }
        except Exception as e:
            logger.error("gmail_parse_message_failed", message_id=message_id, error=str(e))
            return None

    def _extract_body(self, payload: dict) -> str:
        mime_type = payload.get("mimeType", "")

        if mime_type == "text/plain":
            data = payload.get("body", {}).get("data", "")
            return self._decode_base64(data)

        if mime_type == "text/html":
            data = payload.get("body", {}).get("data", "")
            return self._strip_html(self._decode_base64(data))

        if "parts" in payload:
            text_content = None
            html_content = None

            for part in payload["parts"]:
                part_type = part.get("mimeType", "")
                if part_type == "text/plain":
                    text_content = self._decode_base64(part.get("body", {}).get("data", ""))
                elif part_type == "text/html":
                    html_content = self._strip_html(
                        self._decode_base64(part.get("body", {}).get("data", ""))
                    )
                elif part_type.startswith("multipart/"):
                    nested = self._extract_body(part)
                    if nested:
                        text_content = nested

            return text_content or html_content or ""

        return ""

    def _decode_base64(self, data: str) -> str:
        if not data:
            return ""
        padding = 4 - len(data) % 4
        if padding != 4:
            data += "=" * padding
        try:
            return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        except Exception:
            return ""

    def _strip_html(self, content: str) -> str:
        content = re.sub(r"<style[^>]*>.*?</style>", "", content, flags=re.DOTALL)
        content = re.sub(r"<script[^>]*>.*?</script>", "", content, flags=re.DOTALL)
        content = re.sub(r"<[^>]+>", " ", content)
        content = html.unescape(content)
        content = re.sub(r"[ \t]+", " ", content)
        content = re.sub(r"\n{3,}", "\n\n", content)
        return content.strip()

    def _clean_body(self, body: str) -> str:
        """Strip quoted reply chains and common signature markers."""
        # Gmail wraps "On [date] [name] <email> wrote:" across two lines.
        # Remove the whole block from that pattern onwards before line-by-line processing.
        body = re.sub(
            r"\nOn .{0,300}wrote:\s*$",
            "",
            body,
            flags=re.MULTILINE | re.DOTALL,
        )

        lines = body.splitlines()
        clean = []
        for line in lines:
            stripped = line.strip()
            if re.match(r"^>+\s?", stripped):
                break
            if re.match(r"^On .+wrote:", stripped):
                break
            if stripped.startswith("-----"):
                break
            if stripped in ("--", "—", "___", "__"):
                break
            clean.append(line)

        return "\n".join(clean).strip()

    def send_reply(
        self,
        to: str,
        subject: str,
        body: str,
        thread_id: str,
        cc: str | None = None,
        in_reply_to: str | None = None,
        mailbox: str = "me",
    ) -> None:
        service = self._get_service()

        reply_subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"

        message = MIMEMultipart("alternative")
        message["To"] = to
        message["Subject"] = reply_subject
        if cc:
            message["Cc"] = cc
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
            message["References"] = in_reply_to

        plain_part = MIMEText(body, "plain")
        message.attach(plain_part)

        if not in_reply_to:
            logger.warning("gmail_reply_missing_in_reply_to", to=to, subject=reply_subject)

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        service.users().messages().send(
            userId=mailbox,
            body={"raw": raw, "threadId": thread_id},
        ).execute()

        logger.info(
            "gmail_reply_sent",
            to=to,
            cc=cc or "none",
            subject=reply_subject,
            in_reply_to=in_reply_to or "not set",
        )

    def mark_as_read(self, message_id: str, mailbox: str = "me") -> None:
        service = self._get_service()
        service.users().messages().modify(
            userId=mailbox,
            id=message_id,
            body={"removeLabelIds": ["UNREAD"]},
        ).execute()
