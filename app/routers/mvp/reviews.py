from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.mvp_security import require_mvp_role
from app.database.mvp_session import get_mvp_db
from app.models.mvp import MVPProviderProfile, MVPUser
from app.schemas.mvp_review import (
    AdminReviewItem,
    AdminReviewModerationRequest,
    AdminReviewsPage,
    ListingRatingSummary,
    ProviderReviewsResponse,
    PublicListingReviewsResponse,
    ReviewCategory,
    ReviewCreateRequest,
    ReviewEligibilityResponse,
    ReviewStatus,
    ReviewUpdateRequest,
    TravelerReviewItem,
    TravelerReviewsPage,
)
from app.services import mvp_review

router = APIRouter(tags=["MVP Ratings & Reviews"])


def _require_approved_provider(
    current_user: MVPUser = Depends(require_mvp_role("provider")),
) -> MVPProviderProfile:
    provider = current_user.provider_profile
    if provider is None:
        from fastapi import HTTPException
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Provider profile required.")
    return provider


# ---------------------------------------------------------------------------
# Traveler Endpoints
# ---------------------------------------------------------------------------

@router.get(
    "/bookings/{booking_id}/review-eligibility",
    response_model=ReviewEligibilityResponse,
)
def booking_review_eligibility(
    booking_id: int,
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.check_eligibility(db, current_user, booking_id)


@router.post(
    "/bookings/{booking_id}/review",
    response_model=TravelerReviewItem,
    status_code=status.HTTP_201_CREATED,
)
def create_booking_review(
    booking_id: int,
    req: ReviewCreateRequest,
    request: Request,
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.create_review(db, current_user, booking_id, req, request)


@router.get(
    "/bookings/{booking_id}/review",
    response_model=TravelerReviewItem,
)
def get_booking_review(
    booking_id: int,
    request: Request,
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_booking_review(db, current_user, booking_id, request)


@router.patch(
    "/reviews/{review_id}",
    response_model=TravelerReviewItem,
)
def update_review(
    review_id: int,
    req: ReviewUpdateRequest,
    request: Request,
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.update_review(db, current_user, review_id, req, request)


@router.delete(
    "/reviews/{review_id}",
    response_model=TravelerReviewItem,
)
def withdraw_review(
    review_id: int,
    request: Request,
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.withdraw_review(db, current_user, review_id, request)


@router.get(
    "/reviews/my",
    response_model=TravelerReviewsPage,
)
def my_reviews(
    request: Request,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    current_user: MVPUser = Depends(require_mvp_role("traveler")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_traveler_reviews(db, current_user, page, limit, request)


# ---------------------------------------------------------------------------
# Public Endpoints
# ---------------------------------------------------------------------------

@router.get(
    "/listings/{listing_id}/reviews",
    response_model=PublicListingReviewsResponse,
)
def listing_reviews(
    listing_id: int,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(10, ge=1, le=50),
    rating: int | None = Query(None, ge=1, le=5),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_public_reviews(db, listing_id, page, limit, rating)


@router.get(
    "/listings/{listing_id}/rating-summary",
    response_model=ListingRatingSummary,
)
def listing_rating_summary(
    listing_id: int,
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_listing_rating_summary(db, listing_id)


# ---------------------------------------------------------------------------
# Provider Endpoints (Read-Only)
# ---------------------------------------------------------------------------

@router.get(
    "/provider/reviews",
    response_model=ProviderReviewsResponse,
)
def provider_reviews(
    listing_id: int | None = Query(None, gt=0),
    category: ReviewCategory | None = None,
    rating: int | None = Query(None, ge=1, le=5),
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    provider: MVPProviderProfile = Depends(_require_approved_provider),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_provider_reviews(
        db, provider, listing_id, category, rating, page, limit
    )


@router.get(
    "/provider/listings/{listing_id}/reviews",
    response_model=ProviderReviewsResponse,
)
def provider_listing_reviews(
    listing_id: int,
    rating: int | None = Query(None, ge=1, le=5),
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    provider: MVPProviderProfile = Depends(_require_approved_provider),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_provider_reviews(
        db, provider, listing_id, None, rating, page, limit
    )


# ---------------------------------------------------------------------------
# Admin Moderation Endpoints
# ---------------------------------------------------------------------------

@router.get(
    "/admin/reviews",
    response_model=AdminReviewsPage,
)
def admin_reviews(
    category: ReviewCategory | None = None,
    rating: int | None = Query(None, ge=1, le=5),
    status_filter: ReviewStatus | None = Query(None, alias="status"),
    date_from: str | None = Query(None, max_length=20),
    date_to: str | None = Query(None, max_length=20),
    search: str | None = Query(None, max_length=120),
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    _admin: MVPUser = Depends(require_mvp_role("admin", "super_admin")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_admin_reviews(
        db, category, rating, status_filter, date_from, date_to, search, page, limit
    )


@router.get(
    "/admin/reviews/{review_id}",
    response_model=AdminReviewItem,
)
def admin_review_detail(
    review_id: int,
    _admin: MVPUser = Depends(require_mvp_role("admin", "super_admin")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.get_admin_review_detail(db, review_id)


@router.patch(
    "/admin/reviews/{review_id}/moderation",
    response_model=AdminReviewItem,
)
def admin_moderate_review(
    review_id: int,
    req: AdminReviewModerationRequest,
    admin_user: MVPUser = Depends(require_mvp_role("admin", "super_admin")),
    db: Session = Depends(get_mvp_db),
):
    return mvp_review.moderate_review(db, admin_user, review_id, req)
