from flask import Blueprint, render_template
from flask_login import login_required
from app.models import GroundStation
from app.permissions import permission_required

stations_bp = Blueprint("stations", __name__)

@stations_bp.route("/stations")
@login_required
@permission_required("view_satellites")
def list_stations():
    stations = GroundStation.query.order_by(GroundStation.name).all()
    return render_template("stations.html", stations=stations)