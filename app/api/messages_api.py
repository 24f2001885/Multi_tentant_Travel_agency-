"""
Tenant-Scoped Outbound Messaging REST API (/api/v1/messages/send & status) (Milestone P19).
Uses tenant API keys with scope enforcement & rate limiting and routes identically
through notification_service.dispatch() for sender verification, consent, ledger, and metering.
"""

import uuid
from flask import g, request
from flask_restful import Resource

from app.extensions import db
from app.models.message_log import MessageLog
from app.models.user import User
from app.services import billing_service, notification_service


def _extract_api_key_header() -> str:
    auth_hdr = request.headers.get("Authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return request.headers.get("X-API-Key", "").strip()


class MessageSendApiResource(Resource):
    def post(self):
        raw_key = _extract_api_key_header()
        expected_org = getattr(g, "organization", None)
        try:
            api_key = billing_service.authenticate_api_key(
                raw_key,
                required_scope="messages:send",
                expected_org_id=expected_org.id if expected_org else None,
            )
        except billing_service.ApiKeyAuthError as err:
            return {"error": str(err)}, err.status_code

        payload = request.get_json(silent=True) or {}
        channel = (payload.get("channel") or "").strip().lower()
        category = (payload.get("category") or "transactional").strip().lower()
        template_key = (payload.get("template_key") or "api_notification").strip()
        if channel not in ("email", "sms", "whatsapp"):
            return {"error": "Invalid channel; must be email, sms, or whatsapp."}, 400
        if category not in ("transactional", "marketing"):
            return {"error": "Invalid category; must be transactional or marketing."}, 400

        # Resolve target recipient strictly within the API key's organization
        user = None
        if payload.get("user_id") is not None:
            user = User.query.filter_by(
                id=payload.get("user_id"),
                organization_id=api_key.organization_id,
            ).first()
        elif payload.get("recipient_email"):
            user = User.query.filter_by(
                email=str(payload["recipient_email"]).strip().lower(),
                organization_id=api_key.organization_id,
            ).first()

        if user is None:
            return {"error": "Recipient user not found in this organization."}, 404

        ctx = dict(payload.get("context") or {})
        ctx["originating_system"] = "api_client"
        ctx["api_key_id"] = str(api_key.id)
        if payload.get("subject"):
            ctx["subject"] = payload["subject"]
        if payload.get("body"):
            ctx["body"] = payload["body"]
        if payload.get("idempotency_key"):
            ctx["idempotency_key"] = str(payload["idempotency_key"])[:128]

        status, prov_id = notification_service.dispatch(
            user=user,
            channel=channel,
            category=category,
            template_key=template_key,
            context=ctx,
            critical=bool(payload.get("critical", False)),
        )
        db.session.commit()

        http_code = 202 if status in ("sent", "delivered", "pending") else (402 if status == "blocked" else 200)
        return {
            "status": status,
            "provider_message_id": prov_id,
            "organization_id": str(api_key.organization_id),
        }, http_code


class MessageStatusApiResource(Resource):
    def get(self, id: str):
        raw_key = _extract_api_key_header()
        expected_org = getattr(g, "organization", None)
        try:
            api_key = billing_service.authenticate_api_key(
                raw_key,
                required_scope="messages:read",
                expected_org_id=expected_org.id if expected_org else None,
            )
        except billing_service.ApiKeyAuthError as err:
            return {"error": str(err)}, err.status_code

        try:
            log_uuid = uuid.UUID(id)
        except (ValueError, TypeError):
            return {"error": "Invalid message ID."}, 404

        row = MessageLog.query.filter_by(
            id=log_uuid,
            organization_id=api_key.organization_id,
        ).first()
        if row is None:
            return {"error": "Message not found."}, 404

        return {
            "id": str(row.id),
            "channel": row.channel,
            "category": row.category,
            "status": row.status,
            "provider_message_id": row.provider_message_id,
            "attempt_count": row.attempt_count,
        }, 200
