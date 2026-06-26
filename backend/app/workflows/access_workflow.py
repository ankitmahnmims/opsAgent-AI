import difflib

import structlog

from app.database.session import AsyncSessionLocal
from app.integrations.github_client import GitHubRepoNotFound, GitHubUserNotFound
from app.models.request import Request
from app.models.user import User
from app.services.approval_service import ApprovalService
from app.services.audit_service import AuditService
from app.services.request_service import RequestService
from app.services.user_service import UserService
from app.tools.github_tool import GitHubTool
from app.tools.gmail_tool import GmailTool

logger = structlog.get_logger()

APPROVE_KEYWORDS = {"approve", "approved", "grant", "granted", "yes", "ok", "confirm", "confirmed", "lgtm"}
DENY_KEYWORDS = {"deny", "denied", "reject", "rejected", "no", "decline", "declined", "nope"}


def detect_decision(body: str) -> str | None:
    words = set(body.lower().split())
    if words & APPROVE_KEYWORDS:
        return "approved"
    if words & DENY_KEYWORDS:
        return "rejected"
    return None


def detect_permission_override(body: str) -> str | None:
    """
    Check if the manager explicitly specified a permission level in their reply.
    Returns 'push' (write) or 'pull' (read), or None if not mentioned.
    """
    body_lower = body.lower()
    if any(w in body_lower for w in ("write", "push")):
        return "push"
    if any(w in body_lower for w in ("read", "pull", "view only")):
        return "pull"
    return None


def _extract_repo(entities: dict) -> str | None:
    for key in ("repository", "repo", "resource_name", "repo_name"):
        if entities.get(key):
            return entities[key]
    return None


def _extract_permission(entities: dict) -> str:
    role = entities.get("role") or entities.get("access_level") or entities.get("permission") or "read"
    return "push" if "write" in role.lower() else "pull"


class AccessWorkflow:
    def __init__(self, github_tool: GitHubTool, gmail_tool: GmailTool):
        self.github_tool = github_tool
        self.gmail_tool = gmail_tool

    async def _resolve_repo(self, typo: str) -> tuple[str | None, list[str]]:
        """
        Returns (auto_corrected_name, suggestions).
        - similarity >= 0.85, single match → auto_corrected_name set, grant proceeds silently
        - lower confidence → suggestions shown, developer must re-reply
        """
        try:
            all_repos = await self.github_tool.list_repos()
            high = difflib.get_close_matches(typo, all_repos, n=1, cutoff=0.85)
            if high:
                return high[0], []
            suggestions = difflib.get_close_matches(typo, all_repos, n=3, cutoff=0.6)
            return None, suggestions
        except Exception:
            return None, []

    async def handle_approval_reply(
        self,
        email_data: dict,
        pending_request: Request,
        manager: User,
    ) -> None:
        """Called when a manager replies to a pending_approval thread."""
        body = email_data.get("body", "")
        decision = detect_decision(body)

        if decision is None:
            logger.info(
                "approval_reply_ambiguous",
                sender=manager.email,
                request_id=str(pending_request.id),
                body_preview=body[:80],
            )
            return

        permission_override = detect_permission_override(body)

        # If no explicit approve/deny keyword but a permission level is mentioned
        # (e.g. "Please Give Push Access"), treat it as implicit approval
        if decision is None and permission_override:
            deny_words = set(body.lower().split()) & DENY_KEYWORDS
            if not deny_words:
                decision = "approved"
                logger.info(
                    "implicit_approval_via_permission",
                    manager=manager.email,
                    permission=permission_override,
                )

        if decision is None:
            logger.info(
                "approval_reply_ambiguous",
                sender=manager.email,
                request_id=str(pending_request.id),
                body_preview=body[:80],
            )
            return

        if permission_override:
            logger.info(
                "manager_permission_override",
                manager=manager.email,
                permission=permission_override,
            )

        if decision == "approved":
            await self._grant(email_data, pending_request, manager, permission_override=permission_override)
        else:
            await self._deny(email_data, pending_request, manager)

    async def _grant(
        self,
        email_data: dict,
        request: Request,
        manager: User,
        permission_override: str | None = None,
    ) -> None:
        entities = (request.parsed_intent or {}).get("entities", {})
        repo_name = _extract_repo(entities)
        # Manager's explicit permission takes priority over what was in the original request
        permission = permission_override or _extract_permission(entities)
        requester_email = (request.metadata_ or {}).get("requester_email", "")
        thread_id = email_data["thread_id"]
        subject = email_data["subject"]
        internet_message_id = email_data.get("internet_message_id")

        # Read phase — fresh session, no writes
        async with AsyncSessionLocal() as read_db:
            user_svc = UserService(read_db)
            requester = await user_svc.get_by_email(requester_email)

        if not requester or not requester.github_username:
            logger.warning("github_username_missing", requester_email=requester_email)
            await self.gmail_tool.send_reply(
                to=requester_email,
                subject=subject,
                body=(
                    f"Your access request has been approved by {manager.name or manager.email}.\n\n"
                    f"However, we don't have your GitHub username on file.\n"
                    f"Please reply with your GitHub username so we can grant access to {repo_name}."
                ),
                thread_id=thread_id,
                in_reply_to=internet_message_id,
            )
            return

        if not repo_name:
            logger.error("repo_not_found_in_request", request_id=str(request.id))
            return

        # Grant GitHub access (external call, no DB session open)
        try:
            await self.github_tool.add_collaborator(
                repo_name=repo_name,
                github_username=requester.github_username,
                permission=permission,
            )
        except GitHubRepoNotFound:
            auto_corrected, suggestions = await self._resolve_repo(repo_name)

            if auto_corrected:
                # High-confidence typo fix — retry silently with corrected name
                logger.info("repo_name_auto_corrected", original=repo_name, corrected=auto_corrected)
                try:
                    await self.github_tool.add_collaborator(
                        repo_name=auto_corrected,
                        github_username=requester.github_username,
                        permission=permission,
                    )
                    repo_name = auto_corrected  # use corrected name in the notification below
                except Exception as e:
                    logger.error("auto_corrected_grant_failed", corrected=auto_corrected, error=str(e))
                    auto_corrected = None

            if not auto_corrected:
                logger.error("github_repo_not_found", repo=repo_name)
                suggestion_text = (
                    f"Did you mean: {', '.join(repr(s) for s in suggestions)}?\n\n"
                    if suggestions else ""
                )
                await self.gmail_tool.send_reply(
                    to=requester_email,
                    subject=subject,
                    body=(
                        f"Could not grant access: repository '{repo_name}' was not found "
                        f"in the {self.github_tool.client.org_name} organisation.\n\n"
                        f"{suggestion_text}"
                        f"Please reply with the correct repository name."
                    ),
                    thread_id=thread_id,
                    in_reply_to=internet_message_id,
                )
                return

        except GitHubUserNotFound:
            logger.error("github_user_not_found", github_username=requester.github_username)
            await self.gmail_tool.send_reply(
                to=requester_email,
                subject=subject,
                body=f"Could not grant access: GitHub user '{requester.github_username}' was not found.",
                thread_id=thread_id,
                in_reply_to=internet_message_id,
            )
            return

        # Write phase — fresh session for DB updates
        role_label = "write" if permission == "push" else "read"
        async with AsyncSessionLocal() as write_db:
            async with write_db.begin():
                await RequestService(write_db).update_status(request.id, "granted")
                await ApprovalService(write_db).create(
                    request_id=request.id,
                    approver_id=manager.id,
                    decision="approved",
                )
                await AuditService(write_db).log(
                    action="access.granted",
                    actor_email=manager.email,
                    request_id=request.id,
                    entity_type="github_repo",
                    entity_id=repo_name,
                    old_state={"status": "pending_approval"},
                    new_state={
                        "status": "granted",
                        "github_username": requester.github_username,
                        "repo": repo_name,
                        "permission": permission,
                    },
                )

        # Notify thread — no reply to manager, just the outcome
        await self.gmail_tool.send_reply(
            to=requester_email,
            subject=subject,
            body=(
                f"Access has been granted to {requester_email} on "
                f"{repo_name} ({role_label}).\n\n"
                f"GitHub username: {requester.github_username}\n"
                f"Approved by: {manager.name or manager.email}\n"
                f"Request ID: {request.ulid}"
            ),
            thread_id=thread_id,
            in_reply_to=internet_message_id,
        )

        logger.info(
            "access_granted",
            requester=requester_email,
            github_username=requester.github_username,
            repo=repo_name,
            permission=permission,
            approved_by=manager.email,
        )

    async def _deny(
        self,
        email_data: dict,
        request: Request,
        manager: User,
    ) -> None:
        entities = (request.parsed_intent or {}).get("entities", {})
        repo_name = _extract_repo(entities) or "the requested resource"
        requester_email = (request.metadata_ or {}).get("requester_email", "")
        thread_id = email_data["thread_id"]
        subject = email_data["subject"]
        internet_message_id = email_data.get("internet_message_id")

        async with AsyncSessionLocal() as write_db:
            async with write_db.begin():
                await RequestService(write_db).update_status(request.id, "rejected")
                await ApprovalService(write_db).create(
                    request_id=request.id,
                    approver_id=manager.id,
                    decision="rejected",
                )
                await AuditService(write_db).log(
                    action="access.denied",
                    actor_email=manager.email,
                    request_id=request.id,
                    entity_type="github_repo",
                    entity_id=repo_name,
                    old_state={"status": "pending_approval"},
                    new_state={"status": "rejected"},
                )

        await self.gmail_tool.send_reply(
            to=requester_email,
            subject=subject,
            body=(
                f"Your access request for {repo_name} has been denied.\n\n"
                f"If you have questions, please follow up with {manager.name or manager.email}.\n"
                f"Request ID: {request.ulid}"
            ),
            thread_id=thread_id,
            in_reply_to=internet_message_id,
        )

        logger.info(
            "access_denied",
            requester=requester_email,
            repo=repo_name,
            denied_by=manager.email,
        )
