from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from wechat_agent.api.security import principal_from_request
from wechat_agent.persistence.repositories import AuditLogRepository


def record_audit_event(
    *,
    session: Session,
    request: Request,
    action: str,
    resource_type: str,
    outcome: str = "success",
    resource_id: str | None = None,
    metadata_json: dict[str, Any] | None = None,
) -> None:
    principal = principal_from_request(request)
    request_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    AuditLogRepository(session).record_event(
        actor=principal.actor,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        request_id=request_id,
        metadata_json=metadata_json,
    )
