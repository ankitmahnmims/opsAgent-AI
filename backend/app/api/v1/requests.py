import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.dependencies import get_db
from app.integrations.github_client import GitHubClient
from app.services.request_service import RequestService
from app.services.user_service import UserService
from app.tools.github_tool import GitHubTool
from app.tools.gmail_tool import GmailTool
from app.integrations.gmail_client import GmailClient
from app.workflows.access_workflow import AccessWorkflow

router = APIRouter()
logger = structlog.get_logger()


class ApprovalPayload(BaseModel):
    approver_email: str
    decision: str = "approved"  # approved | rejected
    comment: str | None = None


@router.post("/{ulid}/approve")
async def manual_approve(
    ulid: str,
    payload: ApprovalPayload,
    db: AsyncSession = Depends(get_db),
):
    """
    Manually approve or reject a request by its ULID.
    Useful for testing or when email-based approval isn't possible.
    """
    async with db.begin():
        request_svc = RequestService(db)
        request = await request_svc.get_by_ulid(ulid)

        if not request:
            raise HTTPException(status_code=404, detail=f"Request {ulid} not found")

        if request.status != "pending_approval":
            raise HTTPException(
                status_code=400,
                detail=f"Request is '{request.status}', not 'pending_approval'",
            )

        user_svc = UserService(db)
        is_mgr, manager = await user_svc.is_manager(payload.approver_email)
        if not is_mgr:
            raise HTTPException(
                status_code=403,
                detail=f"{payload.approver_email} is not registered as a manager",
            )

    if payload.decision == "rejected":
        # For denial, just update status — no GitHub call needed
        async with db.begin():
            from app.services.approval_service import ApprovalService
            from app.services.audit_service import AuditService
            request_svc = RequestService(db)
            approval_svc = ApprovalService(db)
            audit_svc = AuditService(db)
            await request_svc.update_status(request.id, "rejected")
            await approval_svc.create(request_id=request.id, approver_id=manager.id, decision="rejected", comment=payload.comment)
            await audit_svc.log(action="access.denied", actor_email=manager.email, request_id=request.id)
        return {"status": "rejected", "request_id": ulid}

    # Grant access via GitHub
    if not settings.GITHUB_TOKEN:
        raise HTTPException(status_code=503, detail="GITHUB_TOKEN not configured")

    github_tool = GitHubTool(
        GitHubClient(token=settings.GITHUB_TOKEN, org_name=settings.GITHUB_ORG)
    )
    gmail_tool = GmailTool(
        GmailClient(
            credentials_path=settings.GMAIL_CREDENTIALS_PATH,
            token_path=settings.GMAIL_TOKEN_PATH,
        )
    )
    access_workflow = AccessWorkflow(github_tool=github_tool, gmail_tool=gmail_tool)

    # Build a minimal email_data so the workflow can send the notification
    requester_email = (request.metadata_ or {}).get("requester_email", "")
    thread_id = (request.metadata_ or {}).get("gmail_thread_id", "")
    email_data = {
        "thread_id": thread_id,
        "subject": f"Re: {request.raw_message[:60]}",
        "body": payload.decision,
        "from": manager.email,
        "cc": None,
        "message_id": "",
    }

    async with db.begin() as _write_db:
        await access_workflow._grant(
            email_data=email_data,
            request=request,
            manager=manager,
            db=db,
        )

    return {"status": "granted", "request_id": ulid}
