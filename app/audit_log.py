"""
Helps to record a security event. Can call it anywhere where
security-relevant happens.
"""
from flask import request
from app.models import db, AuditEvent


def log_event(event_type, username, detail=""):
    """Save one security event with the time and the visitor's IP address."""
    event = AuditEvent(
        username=username,
        event_type=event_type,
        detail=detail,
        ip_address=request.remote_addr,  # where the request came from
    )
    db.session.add(event)
    db.session.commit()