from datetime import datetime, time, timezone
import math

from fastapi import HTTPException, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.mvp import (
    MVPAdminAuditLog,
    MVPBooking,
    MVPListing,
    MVPListingReview,
    MVPProviderProfile,
    MVPUser,
)
from app.schemas.mvp_review import (
    AdminReviewItem,
    AdminReviewModerationRequest,
    AdminReviewsPage,
    AdminReviewStats,
    ListingRatingSummary,
    ProviderReviewItem,
    ProviderReviewsResponse,
    PublicListingReviewsResponse,
    PublicReviewItem,
    RatingBreakdown,
    ReviewCreateRequest,
    ReviewEligibilityResponse,
    ReviewUpdateRequest,
    TravelerReviewItem,
    TravelerReviewsPage,
)
from app.services import mvp_listing_verification as verification

REVIEWABLE_CATEGORIES = frozenset({"homestay", "adventure", "guide", "bike", "bicycle", "artisan"})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _booking_reference(booking: MVPBooking, listing: MVPListing) -> str:
    prefix = {
        "homestay": "STAY",
        "adventure": "ACT",
        "guide": "GUIDE",
        "bike": "RENT",
        "bicycle": "RENT",
    }.get(listing.category, "BK")
    return f"{prefix}-{booking.id}"


def _listing_primary_photo(request: Request | None, listing: MVPListing) -> str | None:
    if request is None:
        return None
    photos = [
        photo
        for photo in verification.visible_media(listing)
        if photo.storage_key.startswith(verification.PHOTO_PREFIX)
    ]
    if not photos:
        return None
    try:
        return str(request.url_for("public_photo", listing_id=listing.id, photo_id=photos[0].id))
    except Exception:
        return None


def _build_summary(listing_id: int, rating_counts: dict[int, int]) -> ListingRatingSummary:
    total = sum(rating_counts.values())
    if total == 0:
        return ListingRatingSummary(
            listing_id=listing_id,
            average_rating=None,
            total_reviews=0,
            breakdown=RatingBreakdown(),
        )
    weighted = sum(star * count for star, count in rating_counts.items())
    return ListingRatingSummary(
        listing_id=listing_id,
        average_rating=round(weighted / total, 1),
        total_reviews=total,
        breakdown=RatingBreakdown(
            five_star=rating_counts.get(5, 0),
            four_star=rating_counts.get(4, 0),
            three_star=rating_counts.get(3, 0),
            two_star=rating_counts.get(2, 0),
            one_star=rating_counts.get(1, 0),
        ),
    )


def get_listing_rating_summaries(
    db: Session, listing_ids: list[int] | set[int]
) -> dict[int, ListingRatingSummary]:
    ids = sorted({int(lid) for lid in listing_ids if lid})
    if not ids:
        return {}
    rows = db.execute(
        select(
            MVPListingReview.listing_id,
            MVPListingReview.rating,
            func.count(MVPListingReview.id),
        )
        .where(
            MVPListingReview.listing_id.in_(ids),
            MVPListingReview.status == "published",
        )
        .group_by(MVPListingReview.listing_id, MVPListingReview.rating)
    ).all()

    grouped: dict[int, dict[int, int]] = {lid: {} for lid in ids}
    for lid, rating, count in rows:
        grouped.setdefault(int(lid), {})[int(rating)] = int(count)
    return {lid: _build_summary(lid, counts) for lid, counts in grouped.items()}


def attach_listing_ratings(db: Session, items: list) -> list:
    if not items:
        return items
    targets: list[tuple[int, object]] = []
    for item in items:
        if hasattr(item, "listing") and getattr(item, "listing") is not None:
            inner = getattr(item, "listing")
            if hasattr(inner, "id"):
                targets.append((int(inner.id), inner))
        elif hasattr(item, "listing_id"):
            targets.append((int(getattr(item, "listing_id")), item))
        elif hasattr(item, "id"):
            targets.append((int(getattr(item, "id")), item))
    if not targets:
        return items
    summaries = get_listing_rating_summaries(db, [lid for lid, _ in targets])
    for lid, target in targets:
        summary = summaries.get(lid)
        if summary is not None:
            if hasattr(target, "rating"):
                setattr(target, "rating", summary.average_rating)
            if hasattr(target, "review_count"):
                setattr(target, "review_count", summary.total_reviews)
    return items


def get_listing_rating_summary(db: Session, listing_id: int) -> ListingRatingSummary:
    listing = db.get(MVPListing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found.")
    return get_listing_rating_summaries(db, [listing_id]).get(
        listing_id, ListingRatingSummary(listing_id=listing_id)
    )


def _require_traveler_booking(db: Session, traveler: MVPUser, booking_id: int) -> MVPBooking:
    booking = db.scalar(
        select(MVPBooking)
        .options(joinedload(MVPBooking.listing))
        .where(MVPBooking.id == booking_id)
    )
    if booking is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found.")
    if booking.traveler_id != traveler.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only review your own bookings.")
    return booking


def check_eligibility(
    db: Session, traveler: MVPUser, booking_id: int
) -> ReviewEligibilityResponse:
    booking = _require_traveler_booking(db, traveler, booking_id)
    existing = db.scalar(
        select(MVPListingReview).where(MVPListingReview.booking_id == booking.id)
    )
    if existing is not None:
        return ReviewEligibilityResponse(
            booking_id=booking.id,
            listing_id=booking.listing_id,
            eligible=False,
            reason="This booking has already been reviewed.",
            existing_review_id=existing.id,
            can_edit=existing.status == "published",
        )
    if booking.listing.category not in REVIEWABLE_CATEGORIES:
        return ReviewEligibilityResponse(
            booking_id=booking.id,
            listing_id=booking.listing_id,
            eligible=False,
            reason="Reviews are not supported for this service category.",
        )
    if booking.status != "completed":
        return ReviewEligibilityResponse(
            booking_id=booking.id,
            listing_id=booking.listing_id,
            eligible=False,
            reason="Only completed bookings can be reviewed.",
        )
    return ReviewEligibilityResponse(
        booking_id=booking.id,
        listing_id=booking.listing_id,
        eligible=True,
    )


def create_review(
    db: Session,
    traveler: MVPUser,
    booking_id: int,
    req: ReviewCreateRequest,
    request: Request | None = None,
) -> TravelerReviewItem:
    booking = _require_traveler_booking(db, traveler, booking_id)
    if booking.listing.category not in REVIEWABLE_CATEGORIES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Reviews are not supported for this service category.",
        )
    if booking.status != "completed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only completed bookings can receive a review.",
        )
    existing = db.scalar(
        select(MVPListingReview).where(MVPListingReview.booking_id == booking.id)
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This booking has already been reviewed.",
        )

    now = _utc_now()
    review = MVPListingReview(
        booking_id=booking.id,
        listing_id=booking.listing_id,
        traveler_id=traveler.id,
        rating=req.rating,
        comment=req.comment,
        status="published",
        created_at=now,
        updated_at=now,
    )
    db.add(review)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This booking has already been reviewed.",
        ) from exc
    db.refresh(review)
    return _to_traveler_item(review, booking, booking.listing, request)


def get_booking_review(
    db: Session,
    traveler: MVPUser,
    booking_id: int,
    request: Request | None = None,
) -> TravelerReviewItem:
    booking = _require_traveler_booking(db, traveler, booking_id)
    review = db.scalar(
        select(MVPListingReview).where(MVPListingReview.booking_id == booking.id)
    )
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No review found for this booking.")
    return _to_traveler_item(review, booking, booking.listing, request)


def update_review(
    db: Session,
    traveler: MVPUser,
    review_id: int,
    req: ReviewUpdateRequest,
    request: Request | None = None,
) -> TravelerReviewItem:
    review = db.scalar(
        select(MVPListingReview)
        .options(
            joinedload(MVPListingReview.booking),
            joinedload(MVPListingReview.listing).joinedload(MVPListing.media),
        )
        .where(MVPListingReview.id == review_id)
    )
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Review not found.")
    if review.traveler_id != traveler.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You can only edit your own reviews.",
        )
    if review.status == "withdrawn":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Withdrawn reviews cannot be edited.",
        )
    if review.status == "hidden":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This review was hidden by an administrator and cannot be edited.",
        )

    fields_set = req.model_fields_set
    if "rating" in fields_set and req.rating is not None:
        review.rating = req.rating
    if "comment" in fields_set:
        review.comment = req.comment
    review.updated_at = _utc_now()
    db.commit()
    db.refresh(review)
    return _to_traveler_item(review, review.booking, review.listing, request)


def withdraw_review(
    db: Session,
    traveler: MVPUser,
    review_id: int,
    request: Request | None = None,
) -> TravelerReviewItem:
    review = db.scalar(
        select(MVPListingReview)
        .options(
            joinedload(MVPListingReview.booking),
            joinedload(MVPListingReview.listing).joinedload(MVPListing.media),
        )
        .where(MVPListingReview.id == review_id)
    )
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Review not found.")
    if review.traveler_id != traveler.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You can only withdraw your own reviews.",
        )
    if review.status != "withdrawn":
        review.status = "withdrawn"
        review.updated_at = _utc_now()
        db.commit()
        db.refresh(review)
    return _to_traveler_item(review, review.booking, review.listing, request)


def get_traveler_reviews(
    db: Session,
    traveler: MVPUser,
    page: int,
    limit: int,
    request: Request | None = None,
) -> TravelerReviewsPage:
    base = select(MVPListingReview).where(MVPListingReview.traveler_id == traveler.id)
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = (
        db.scalars(
            base.options(
                joinedload(MVPListingReview.booking),
                joinedload(MVPListingReview.listing).joinedload(MVPListing.media),
            )
            .order_by(MVPListingReview.created_at.desc(), MVPListingReview.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        .unique()
        .all()
    )
    items = [_to_traveler_item(r, r.booking, r.listing, request) for r in rows]
    pages = max(1, math.ceil(total / limit)) if total else 0
    return TravelerReviewsPage(items=items, total=total, page=page, limit=limit, pages=pages)


def get_public_reviews(
    db: Session,
    listing_id: int,
    page: int,
    limit: int,
    rating_filter: int | None = None,
) -> PublicListingReviewsResponse:
    listing = db.get(MVPListing, listing_id)
    if listing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Listing not found.")

    summary = get_listing_rating_summaries(db, [listing_id]).get(
        listing_id, ListingRatingSummary(listing_id=listing_id)
    )
    query = select(MVPListingReview).where(
        MVPListingReview.listing_id == listing_id,
        MVPListingReview.status == "published",
    )
    if rating_filter is not None:
        query = query.where(MVPListingReview.rating == rating_filter)

    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = (
        db.scalars(
            query.options(joinedload(MVPListingReview.traveler))
            .order_by(MVPListingReview.created_at.desc(), MVPListingReview.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        .unique()
        .all()
    )
    items = [
        PublicReviewItem(
            id=r.id,
            listing_id=r.listing_id,
            rating=r.rating,
            comment=r.comment,
            reviewer_name=r.traveler.full_name if r.traveler else "Traveler",
            verified_booking=True,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]
    pages = math.ceil(total / limit) if total else 0
    return PublicListingReviewsResponse(
        summary=summary,
        items=items,
        total=total,
        page=page,
        limit=limit,
        pages=pages,
    )


def get_provider_reviews(
    db: Session,
    provider: MVPProviderProfile,
    listing_id: int | None,
    category: str | None,
    rating_filter: int | None,
    page: int,
    limit: int,
) -> ProviderReviewsResponse:
    if listing_id is not None:
        owned = db.scalar(
            select(MVPListing).where(
                MVPListing.id == listing_id,
                MVPListing.provider_id == provider.id,
            )
        )
        if owned is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "Owned service listing not found.",
            )

    summary_query = (
        select(MVPListingReview.rating, func.count(MVPListingReview.id))
        .join(MVPListing, MVPListing.id == MVPListingReview.listing_id)
        .where(
            MVPListing.provider_id == provider.id,
            MVPListingReview.status == "published",
        )
    )
    if listing_id is not None:
        summary_query = summary_query.where(MVPListingReview.listing_id == listing_id)
    if category:
        summary_query = summary_query.where(MVPListing.category == category)

    summary_rows = db.execute(summary_query.group_by(MVPListingReview.rating)).all()
    counts = {int(r): int(c) for r, c in summary_rows}
    summary = _build_summary(listing_id or 0, counts)

    query = (
        select(MVPListingReview)
        .join(MVPListing, MVPListing.id == MVPListingReview.listing_id)
        .where(
            MVPListing.provider_id == provider.id,
            MVPListingReview.status == "published",
        )
    )
    if listing_id is not None:
        query = query.where(MVPListingReview.listing_id == listing_id)
    if category:
        query = query.where(MVPListing.category == category)
    if rating_filter is not None:
        query = query.where(MVPListingReview.rating == rating_filter)

    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = (
        db.scalars(
            query.options(
                joinedload(MVPListingReview.listing),
                joinedload(MVPListingReview.traveler),
            )
            .order_by(MVPListingReview.created_at.desc(), MVPListingReview.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        .unique()
        .all()
    )
    items = [
        ProviderReviewItem(
            id=r.id,
            listing_id=r.listing_id,
            listing_title=r.listing.title,
            service_category=r.listing.category,
            reviewer_name=r.traveler.full_name if r.traveler else "Traveler",
            rating=r.rating,
            comment=r.comment,
            verified_booking=True,
            created_at=r.created_at,
        )
        for r in rows
    ]
    pages = math.ceil(total / limit) if total else 0
    return ProviderReviewsResponse(
        summary=summary,
        items=items,
        total=total,
        page=page,
        limit=limit,
        pages=pages,
    )


def get_admin_reviews(
    db: Session,
    category: str | None,
    rating_filter: int | None,
    status_filter: str | None,
    date_from: str | None,
    date_to: str | None,
    search: str | None,
    page: int,
    limit: int,
) -> AdminReviewsPage:
    stat_rows = db.execute(
        select(MVPListingReview.status, func.count(MVPListingReview.id)).group_by(
            MVPListingReview.status
        )
    ).all()
    stat_map = {str(s): int(c) for s, c in stat_rows}
    stats = AdminReviewStats(
        total=sum(stat_map.values()),
        published=stat_map.get("published", 0),
        hidden=stat_map.get("hidden", 0),
        withdrawn=stat_map.get("withdrawn", 0),
    )

    query = (
        select(MVPListingReview)
        .join(MVPListing, MVPListing.id == MVPListingReview.listing_id)
        .join(MVPProviderProfile, MVPProviderProfile.id == MVPListing.provider_id)
    )
    if category:
        query = query.where(MVPListing.category == category)
    if rating_filter is not None:
        query = query.where(MVPListingReview.rating == rating_filter)
    if status_filter:
        query = query.where(MVPListingReview.status == status_filter)
    if date_from:
        try:
            dt_from = datetime.combine(datetime.fromisoformat(date_from).date(), time.min)
            query = query.where(MVPListingReview.created_at >= dt_from)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid date_from format") from exc
    if date_to:
        try:
            dt_to = datetime.combine(datetime.fromisoformat(date_to).date(), time.max)
            query = query.where(MVPListingReview.created_at <= dt_to)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid date_to format") from exc
    if search and search.strip():
        term = search.strip().lower()
        query = query.where(
            or_(
                func.lower(MVPListing.title).contains(term, autoescape=True),
                func.lower(MVPProviderProfile.business_name).contains(term, autoescape=True),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = (
        db.scalars(
            query.options(
                joinedload(MVPListingReview.booking),
                joinedload(MVPListingReview.listing).joinedload(MVPListing.provider),
                joinedload(MVPListingReview.traveler),
            )
            .order_by(MVPListingReview.created_at.desc(), MVPListingReview.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        .unique()
        .all()
    )
    items = [_to_admin_item(r) for r in rows]
    pages = math.ceil(total / limit) if total else 0
    return AdminReviewsPage(
        stats=stats,
        items=items,
        total=total,
        page=page,
        limit=limit,
        pages=pages,
    )


def get_admin_review_detail(db: Session, review_id: int) -> AdminReviewItem:
    review = db.scalar(
        select(MVPListingReview)
        .options(
            joinedload(MVPListingReview.booking),
            joinedload(MVPListingReview.listing).joinedload(MVPListing.provider),
            joinedload(MVPListingReview.traveler),
        )
        .where(MVPListingReview.id == review_id)
    )
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Review not found.")
    return _to_admin_item(review)


def moderate_review(
    db: Session,
    admin_user: MVPUser,
    review_id: int,
    req: AdminReviewModerationRequest,
) -> AdminReviewItem:
    review = db.scalar(
        select(MVPListingReview)
        .options(
            joinedload(MVPListingReview.booking),
            joinedload(MVPListingReview.listing).joinedload(MVPListing.provider),
            joinedload(MVPListingReview.traveler),
        )
        .where(MVPListingReview.id == review_id)
    )
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Review not found.")

    if review.status == "withdrawn":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Reviews voluntarily withdrawn by travelers cannot be moderated or restored.",
        )

    if req.action == "hide":
        if review.status == "hidden":
            raise HTTPException(status.HTTP_409_CONFLICT, "Review is already hidden.")
        review.status = "hidden"
    elif req.action == "restore":
        if review.status != "hidden":
            raise HTTPException(status.HTTP_409_CONFLICT, "Only hidden reviews can be restored.")
        review.status = "published"

    now = _utc_now()
    review.moderated_by = admin_user.id
    review.moderated_at = now
    review.moderation_reason = req.reason
    review.updated_at = now

    audit = MVPAdminAuditLog(
        actor_id=admin_user.id,
        action="review_moderation",
        subject_review_id=review.id,
        reason=f"{req.action}: {req.reason}"[:500],
        occurred_at=now,
    )
    db.add(audit)
    db.commit()
    db.refresh(review)
    return _to_admin_item(review)


def _to_traveler_item(
    review: MVPListingReview,
    booking: MVPBooking,
    listing: MVPListing,
    request: Request | None = None,
) -> TravelerReviewItem:
    return TravelerReviewItem(
        id=review.id,
        booking_id=review.booking_id,
        booking_reference=_booking_reference(booking, listing),
        listing_id=review.listing_id,
        listing_title=listing.title,
        service_category=listing.category,
        primary_image_url=_listing_primary_photo(request, listing),
        rating=review.rating,
        comment=review.comment,
        status=review.status,
        moderation_reason=review.moderation_reason,
        created_at=review.created_at,
        updated_at=review.updated_at,
    )


def _to_admin_item(review: MVPListingReview) -> AdminReviewItem:
    listing = review.listing
    provider = listing.provider if listing else None
    return AdminReviewItem(
        id=review.id,
        booking_id=review.booking_id,
        booking_reference=_booking_reference(review.booking, listing) if review.booking and listing else None,
        listing_id=review.listing_id,
        listing_title=listing.title if listing else f"Listing #{review.listing_id}",
        service_category=listing.category if listing else "unknown",
        provider_id=listing.provider_id if listing else 0,
        provider_name=provider.business_name if provider else "Unknown Provider",
        traveler_id=review.traveler_id,
        traveler_name=review.traveler.full_name if review.traveler else "Traveler",
        rating=review.rating,
        comment=review.comment,
        status=review.status,
        moderated_by=review.moderated_by,
        moderated_at=review.moderated_at,
        moderation_reason=review.moderation_reason,
        created_at=review.created_at,
        updated_at=review.updated_at,
    )
