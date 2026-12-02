from flask import Blueprint, render_template
from flask_login import login_required
from app.models import CommandLog, AuditEvent
from app.permissions import permission_required

audit_bp = Blueprint("audit", __name__)

@audit_bp.route("/audit")
@login_required
@permission_required("view_audit_log")  # seniors and admins only
def command_history():
    # Every command ever sent, newest first
    commands = CommandLog.query.order_by(CommandLog.timestamp.desc()).all()
    # Security events our tool has recorded, newest first
    events = AuditEvent.query.order_by(AuditEvent.timestamp.desc()).all()
    return render_template("audit.html", commands=commands, events=events)