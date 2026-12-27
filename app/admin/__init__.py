from flask import Blueprint

admin_bp = Blueprint(
    "admin", __name__, template_folder="../templates/admin", url_prefix="/admin"
)

from app.admin import routes  # noqa: E402,F401
from app.admin import call_requests_routes  # noqa: E402,F401
from app.admin import roles_routes  # noqa: E402,F401
from app.admin import refund_policy_routes  # noqa: E402,F401
from app.admin import coupons_routes  # noqa: E402,F401
from app.admin import manual_booking_routes  # noqa: E402,F401
from app.admin import campaigns_routes  # noqa: E402,F401
from app.admin import sender_identity_routes  # noqa: E402,F401
from app.admin import template_policy_routes  # noqa: E402,F401
from app.admin import messages_routes  # noqa: E402,F401
from app.admin import billing_routes  # noqa: E402,F401
from app.admin import departures_templates_routes  # noqa: E402,F401
from app.admin import branding_routes  # noqa: E402,F401
from app.admin import ads_routes  # noqa: E402,F401
from app.admin import platform_connect_routes  # noqa: E402,F401