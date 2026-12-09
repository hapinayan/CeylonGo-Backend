"""Transactional email snapshots for the Academic MVP booking services."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.headerregistry import Address
from email.message import EmailMessage
from functools import partial
from html import escape
from threading import BoundedSemaphore, Lock
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from app.core.email import get_smtp_from_email, get_smtp_from_name, send_smtp_message
from app.models.mvp import ArtisanListingSettings

logger = logging.getLogger("uvicorn.error.booking_email")
LOCAL = ZoneInfo("Asia/Colombo")
PROVIDER_PORTAL = "FRONTEND_PROVIDER_BOOKINGS_URL"
TRAVELER_BOOKINGS = "FRONTEND_TRAVELER_BOOKINGS_URL"
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="booking-email")
_capacity = BoundedSemaphore(128)
_expiry_lock = Lock()
_seen_expiries = set()
_started_at = datetime.now(UTC).replace(tzinfo=None)

METHODS = {"at_location": "Pay at location", "simulated": "Simulated online payment"}
PAYMENT_STATES = {
    "unpaid": "Unpaid",
    "demo_pending": "Demo pending",
    "demo_failed": "Demo failed",
    "demo_succeeded": "Demo succeeded",
}


def build_message(recipient, title, intro, rows, action, url_setting):
    msg = EmailMessage()
    msg["From"] = f"{get_smtp_from_name()} <{get_smtp_from_email()}>"
    msg["To"] = Address(addr_spec=recipient)
    msg["Subject"] = f"CeylonGo | {title}"
    url = os.getenv(url_setting, "").strip()
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
        url = ""
    text_rows = "\n".join(f"{label}: {value}" for label, value in rows)
    msg.set_content(
        f"{title}\n\n{intro}\n\n{text_rows}"
        + (f"\n\n{action}: {url}" if url else "")
        + "\n\nCeylonGo | Discover Local. Feel at Home."
    )
    html_rows = "".join(
        f'<tr><th scope="row" align="left" style="padding:8px;color:#082B5C">'
        f'{escape(label)}</th><td style="padding:8px;overflow-wrap:anywhere">'
        f'{escape(str(value))}</td></tr>'
        for label, value in rows
    )
    button = (
        f'<p><a style="background:#0066FF;color:#fff;display:inline-block;'
        f'padding:12px 18px;border-radius:4px;text-decoration:none" '
        f'href="{escape(url, quote=True)}">{escape(action)}</a></p>'
        if url else ""
    )
    msg.add_alternative(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;background:#fff;color:#17263a;font-family:Arial,sans-serif">
<div style="max-width:600px;margin:auto;border:1px solid #dbe4ee">
<div style="background:#082B5C;color:#fff;padding:20px 24px">
<strong style="font-size:24px">CeylonGo</strong><br>Discover Local. Feel at Home.
</div>
<div style="padding:24px">
<h1 style="color:#082B5C;font-size:23px">{escape(title)}</h1>
<p>{escape(intro)}</p>
<table style="width:100%;background:#f4f8ff;border-collapse:collapse">
{html_rows}</table>{button}
</div>
<div style="background:#082B5C;color:#fff;padding:16px 24px">The CeylonGo Team</div>
</div></body></html>""",
        subtype="html",
    )
    return msg


def _deliver(message, *, context):
    try:
        if send_smtp_message(message):
            logger.info("Booking email accepted by SMTP (%s)", context)
        else:
            logger.warning("Booking email was not accepted by SMTP (%s)", context)
    except Exception as exc:
        logger.warning(
            "Booking email worker failed (%s, error=%s)", context, type(exc).__name__,
        )
    finally:
        _capacity.release()


def enqueue(recipient, title, intro, rows, action, url_setting, *, reference, audience):
    context = f"{reference}, audience={audience}, event={title}"
    if not recipient:
        logger.warning("Booking email skipped: missing recipient (%s)", context)
        return False
    if not _capacity.acquire(blocking=False):
        logger.warning("Booking email skipped: queue full (%s)", context)
        return False
    try:
        message = build_message(recipient, title, intro, rows, action, url_setting)
        logger.info("Queueing committed booking email (%s)", context)
        _pool.submit(partial(_deliver, context=context), message)
        return True
    except Exception as exc:
        _capacity.release()
        logger.warning(
            "Booking email enqueue failed (%s, error=%s)", context, type(exc).__name__,
        )
        return False


def local_time(value):
    return value.replace(tzinfo=value.tzinfo or UTC).astimezone(LOCAL)


def _booking_rows(db, booking, status, payment):
    listing = booking.listing
    category = listing.category
    start, end = map(local_time, (booking.starts_at, booking.ends_at))
    start_label, end_label, quantity_label = {
        "homestay": ("Check-in", "Check-out", "Guests"),
        "adventure": ("Session start", "Session end", "Participants"),
        "guide": ("Tour start", "Tour end", "Participants"),
        "bike": ("Pickup", "Return", "Vehicles"),
        "bicycle": ("Pickup", "Return", "Vehicles"),
        "artisan": ("Appointment start", "Appointment end", "Visitors"),
    }[category]
    time_format = "%d %b %Y" if category == "homestay" else "%d %b %Y, %H:%M %Z"
    location = [listing.locality, listing.district]
    if category in {"bike", "bicycle", "artisan"}:
        from app.services import mvp_listing_verification as verification

        if verification.installed(db):
            data = verification.details(db, listing)
            if category == "artisan":
                location.insert(0, data.get("address"))
            else:
                rental = data.get("rental") or {}
                location[:0] = [rental.get("pickup_name"), rental.get("pickup_address")]
    area = ", ".join(dict.fromkeys(filter(None, location)))
    rows = [
        ("Booking reference", booking.booking_reference or f"Booking #{booking.id}"),
        ("Service", listing.title),
        (start_label, start.strftime(time_format)),
        (end_label, end.strftime(time_format)),
        (quantity_label, booking.quantity),
        ("Pickup location" if category in {"bike", "bicycle"} else "Location", area),
    ]
    units = {item.slot.unit_id: item.slot.unit for item in booking.allocations}
    if category == "homestay":
        from app.services.mvp_listing_verification import installed, room_details

        has_metadata = installed(db)
        room_types = [room_details(unit, has_metadata).room_type or unit.label
                      for unit in units.values()]
        if room_types:
            rows.append(("Room type", ", ".join(dict.fromkeys(room_types))))
    elif category == "guide":
        rows.append(("Guide", listing.provider.user.full_name))
        if units:
            rows.append(("Package", ", ".join(unit.label for unit in units.values())))
    elif category == "artisan":
        settings = db.get(ArtisanListingSettings, listing.id)
        rows.extend([("Business", listing.provider.business_name),
                     ("Appointment fee", "Free appointment")])
        if settings and settings.visitor_instructions:
            rows.append(("Visitor instructions", settings.visitor_instructions))
        return rows
    elif category in {"bike", "bicycle"} and units:
        rows.append(("Vehicle", ", ".join(unit.label for unit in units.values())))

    if status != "pending" and payment is None:
        payment = max(booking.payments, key=lambda item: item.attempt_no, default=None)
    rows.extend([
        ("Booking amount", f"{booking.currency} {booking.total_amount:,.2f}"),
        ("Payment method", METHODS[payment.method] if payment else "Not selected"),
        ("Payment status",
         PAYMENT_STATES[payment.status] if payment else "Awaiting selection"),
    ])
    if payment and payment.status == "demo_succeeded" and status in {"cancelled", "rejected"}:
        rows.append(("Refund", "No funds were charged in the payment simulation."))
    return rows


def booking_committed(db, booking, *, status=None, reason=None, payment=None):
    """Called by the service only for a mutation whose commit just succeeded."""
    reference = f"booking_id={booking.id}"
    try:
        listing = booking.listing
        rows = _booking_rows(db, booking, status, payment)
        traveler = booking.traveler
        if status:
            label, intro = {
                "pending": ("Booking request received",
                            "Your request is pending provider confirmation."),
                "confirmed": ("Booking confirmed", "Your booking is confirmed."),
                "rejected": ("Booking rejected", "Your booking request was declined."),
                "cancelled": ("Booking cancelled", "Your booking has been cancelled."),
                "completed": ("Booking completed",
                              "Thank you for booking with CeylonGo. Rate and review "
                              "your completed service from My Bookings."),
            }[status]
            details = rows + [("Booking status", status.capitalize())]
            if reason and status == "rejected":
                details += [("Provider reason", reason)]
            enqueue(
                traveler.email, label, intro, details,
                "Rate and review" if status == "completed" else "View my bookings",
                TRAVELER_BOOKINGS, reference=reference, audience="traveler",
            )
            if status in {"pending", "confirmed", "cancelled"}:
                title, note = {
                    "pending": ("New booking request",
                                "Review this request in the provider portal."),
                    "confirmed": ("Booking confirmation receipt",
                                  "View the confirmed booking in the provider portal."),
                    "cancelled": ("Booking cancelled",
                                  "View the cancelled booking in the provider portal."),
                }[status]
                enqueue(listing.provider.user.email, title, note,
                        details + [("Traveler", traveler.full_name)],
                        "Open provider bookings", PROVIDER_PORTAL,
                        reference=reference, audience="provider")
        if payment and payment.status == "demo_succeeded" and listing.category != "artisan":
            amount = f"{payment.currency} {payment.display_amount:,.2f}"
            enqueue(
                traveler.email, "Simulated payment receipt",
                "Academic demonstration payment. No money was charged or transferred.",
                rows + [("Payment reference", f"Payment #{payment.id}"),
                        ("Simulated amount", amount)],
                "View my bookings", TRAVELER_BOOKINGS,
                reference=reference, audience="traveler",
            )
    except Exception as exc:
        logger.warning(
            "Booking email preparation failed (%s, status=%s, error=%s)",
            reference, status, type(exc).__name__,
        )


def artisan_listing_notice(listing, title, intro, details=()):
    try:
        rows = [
            ("Business", listing.provider.business_name), ("Listing", listing.title), *details,
        ]
        return enqueue(
            listing.provider.user.email, title, intro, rows,
            "Open provider portal", "FRONTEND_ARTISAN_LISTINGS_URL",
            reference=f"listing_id={listing.id}", audience="provider",
        )
    except Exception as exc:
        logger.warning("Artisan email preparation failed (%s)", type(exc).__name__)
        return False


def artisan_expiry_detected(listing, event, ended_at):
    # The existing status check detects expiry on access. Skip pre-start expiries.
    if ended_at is None or ended_at < _started_at:
        return
    key = (listing.id, event, ended_at if event == "subscription" else None)
    title = {
        "subscription": "Listing subscription expired",
        "trial": "Free listing trial ended",
    }[event]
    with _expiry_lock:
        if key in _seen_expiries:
            return
        if artisan_listing_notice(
            listing, title,
            "Review your listing access and renewal options in the provider portal.",
            [("Ended", local_time(ended_at).strftime("%d %b %Y, %H:%M %Z"))],
        ):
            _seen_expiries.add(key)
