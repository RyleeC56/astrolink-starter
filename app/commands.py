"""
Command console and approval queue.

Low and medium risk commands run right away if role allows.
High and critical commands are never run by one person - they become a
request that a different senior or admin has to approve.
"""
from datetime import datetime, timezone
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from app.models import db, Satellite, CommandLog, CommandRequest
from app.simulator import COMMANDS, execute_command
from app.permissions import permission_required, has_permission
from app.audit_log import log_event

commands_bp = Blueprint("commands", __name__)

# Which permission each risk level needs to run immediately.
# High and critical are missing on purpose and always need approval.
RISK_PERMISSION = {
    "low": "send_low_risk",
    "medium": "send_medium_risk",
}
NEEDS_APPROVAL = {"high", "critical"}


def record_command(satellite, command_type, parameter, status, description, user=None):
    """Add one row to the command history shown on the audit log."""
    db.session.add(CommandLog(
        satellite_id=satellite.id,
        user_id=(user or current_user).id,
        command_type=command_type,
        parameter=parameter or None,
        description=description,
        status=status,
        ip_address=request.remote_addr,
    ))
    db.session.commit()


@commands_bp.route("/commands", methods=["GET"])
@login_required
@permission_required("view_satellites")
def console():
    satellites = Satellite.query.order_by(Satellite.name).all()
    my_requests = (CommandRequest.query
                   .filter_by(requested_by_id=current_user.id)
                   .order_by(CommandRequest.requested_at.desc()).limit(10).all())
    return render_template("commands.html", satellites=satellites,
                           commands=COMMANDS, my_requests=my_requests)


@commands_bp.route("/commands", methods=["POST"])
@login_required
@permission_required("view_satellites")
def send_command():
    satellite = db.session.get(Satellite, request.form.get("satellite_id", type=int))
    command_type = request.form.get("command_type", "")
    parameter = request.form.get("parameter", "").strip()
    confirm_name = request.form.get("confirm_name", "").strip()
    reason = request.form.get("reason", "").strip()

    # Reject anything that is not a real satellite or a real command
    if satellite is None or command_type not in COMMANDS:
        abort(400)
    risk = COMMANDS[command_type]["risk"]

    # Anything above low risk requires to retype the satellite's name to prove they mean it
    if risk != "low" and confirm_name != satellite.name:
        flash(f"Confirmation failed: type {satellite.name} exactly to send this command.", "danger")
        return redirect(url_for("commands.console"))

    # High and critical sats never run by one person, and is turned into a request
    if risk in NEEDS_APPROVAL:
        if not has_permission(current_user, "request_commands"):
            log_event("command_denied", current_user.username, f"{command_type} on {satellite.name} ({risk})")
            record_command(satellite, command_type, parameter, "denied", "Role may not request high-risk commands")
            flash(f"Your role can't send or request {risk}-risk commands.", "danger")
            return redirect(url_for("commands.console"))
        new_request = CommandRequest(
            satellite_id=satellite.id, command_type=command_type,
            parameter=parameter or None, reason=reason or None,
            requested_by_id=current_user.id,
        )
        db.session.add(new_request)
        db.session.commit()
        log_event("approval_requested", current_user.username,
                  f"request #{new_request.id}: {command_type} on {satellite.name} ({risk})")
        flash(f"{COMMANDS[command_type]['label']} on {satellite.name} is {risk} risk. "
              f"Sent for approval by a second senior operator or admin.", "warning")
        return redirect(url_for("commands.console"))

    # Low and medium are run immediately - only if role allows risk level
    if not has_permission(current_user, RISK_PERMISSION[risk]):
        log_event("command_denied", current_user.username, f"{command_type} on {satellite.name} ({risk})")
        record_command(satellite, command_type, parameter, "denied", f"Role lacks {RISK_PERMISSION[risk]}")
        flash(f"Your role can't send {risk}-risk commands.", "danger")
        return redirect(url_for("commands.console"))

    try:
        result = execute_command(satellite, command_type, parameter)
        record_command(satellite, command_type, parameter, "executed", result)
        flash(result, "success")
    except ValueError as error:
        record_command(satellite, command_type, parameter, "failed", str(error))
        flash(f"Command failed: {error}", "danger")
    return redirect(url_for("commands.console"))


@commands_bp.route("/approvals")
@login_required
@permission_required("approve_commands")
def approvals():
    pending = (CommandRequest.query.filter_by(status="pending")
               .order_by(CommandRequest.requested_at).all())
    decided = (CommandRequest.query.filter(CommandRequest.status != "pending")
               .order_by(CommandRequest.decided_at.desc()).limit(15).all())
    return render_template("approvals.html", pending=pending, decided=decided, commands=COMMANDS)


@commands_bp.route("/approvals/<int:request_id>/<decision>", methods=["POST"])
@login_required
@permission_required("approve_commands")
def decide(request_id, decision):
    if decision not in ("approve", "reject"):
        abort(400)
    command_request = db.session.get(CommandRequest, request_id)
    if command_request is None or command_request.status != "pending":
        flash("That request is no longer pending.", "warning")
        return redirect(url_for("commands.approvals"))

    # Two-person rule for approval. nobody approves their own request
    if command_request.requested_by_id == current_user.id:
        log_event("self_approval_blocked", current_user.username, f"request #{request_id}")
        flash("You can't approve or reject your own request. A second person has to.", "danger")
        return redirect(url_for("commands.approvals"))

    command_request.decided_by_id = current_user.id
    command_request.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
    satellite = command_request.satellite
    label = f"request #{request_id}: {command_request.command_type} on {satellite.name}"

    if decision == "reject":
        command_request.status = "rejected"
        db.session.commit()
        log_event("request_rejected", current_user.username, label)
        flash(f"Rejected {label}.", "success")
        return redirect(url_for("commands.approvals"))

    try:
        result = execute_command(satellite, command_request.command_type, command_request.parameter)
        command_request.status = "approved"
        command_request.result = result
        db.session.commit()
        record_command(satellite, command_request.command_type, command_request.parameter, "executed",
                       f"{result} (approved by {current_user.username})", user=command_request.requested_by)
        log_event("request_approved", current_user.username, label)
        flash(f"Approved and executed: {result}", "success")
    except ValueError as error:
        command_request.status = "failed"
        command_request.result = str(error)
        db.session.commit()
        log_event("request_failed", current_user.username, f"{label}: {error}")
        flash(f"Approved, but the command failed: {error}", "danger")
    return redirect(url_for("commands.approvals"))