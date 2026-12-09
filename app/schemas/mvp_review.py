from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ReviewStatus = Literal["published", "hidden", "withdrawn"]
ReviewCategory = Literal["homestay", "adventure", "guide", "bike", "bicycle", "artisan"]


def _clean_comment(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


class ReviewCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)

    @field_validator("comment", mode="before")
    @classmethod
    def normalize_comment(cls, value: str | None) -> str | None:
        return _clean_comment(value)


class ReviewUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=500)

    @field_validator("comment", mode="before")
    @classmethod
    def normalize_comment(cls, value: str | None) -> str | None:
        return _clean_comment(value)


class ReviewEligibilityResponse(BaseModel):
    booking_id: int
    listing_id: int
    eligible: bool
    reason: str | None = None
    existing_review_id: int | None = None
    can_edit: bool = False


class RatingBreakdown(BaseModel):
    five_star: int = 0
    four_star: int = 0
    three_star: int = 0
    two_star: int = 0
    one_star: int = 0


class ListingRatingSummary(BaseModel):
    listing_id: int
    average_rating: float | None = None
    total_reviews: int = 0
    breakdown: RatingBreakdown = Field(default_factory=RatingBreakdown)


class PublicReviewItem(BaseModel):
    id: int
    listing_id: int
    rating: int
    comment: str | None = None
    reviewer_name: str
    verified_booking: bool = True
    created_at: datetime
    updated_at: datetime


class PublicListingReviewsResponse(BaseModel):
    summary: ListingRatingSummary
    items: list[PublicReviewItem]
    total: int
    page: int
    limit: int
    pages: int


class TravelerReviewItem(BaseModel):
    id: int
    booking_id: int
    booking_reference: str | None = None
    listing_id: int
    listing_title: str
    service_category: str
    primary_image_url: str | None = None
    rating: int
    comment: str | None = None
    status: ReviewStatus
    moderation_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class TravelerReviewsPage(BaseModel):
    items: list[TravelerReviewItem]
    total: int
    page: int
    limit: int
    pages: int


class ProviderReviewItem(BaseModel):
    id: int
    listing_id: int
    listing_title: str
    service_category: str
    reviewer_name: str
    rating: int
    comment: str | None = None
    verified_booking: bool = True
    created_at: datetime


class ProviderReviewsResponse(BaseModel):
    summary: ListingRatingSummary
    items: list[ProviderReviewItem]
    total: int
    page: int
    limit: int
    pages: int


class AdminReviewItem(BaseModel):
    id: int
    booking_id: int
    booking_reference: str | None = None
    listing_id: int
    listing_title: str
    service_category: str
    provider_id: int
    provider_name: str
    traveler_id: int
    traveler_name: str
    rating: int
    comment: str | None = None
    status: ReviewStatus
    moderated_by: int | None = None
    moderated_at: datetime | None = None
    moderation_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminReviewStats(BaseModel):
    total: int = 0
    published: int = 0
    hidden: int = 0
    withdrawn: int = 0


class AdminReviewsPage(BaseModel):
    stats: AdminReviewStats
    items: list[AdminReviewItem]
    total: int
    page: int
    limit: int
    pages: int


class AdminReviewModerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["hide", "restore"]
    reason: str = Field(min_length=3, max_length=500)
