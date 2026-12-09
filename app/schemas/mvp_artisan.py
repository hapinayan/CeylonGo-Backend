from datetime import date, datetime, time
from decimal import Decimal
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

VisitMode = Literal["appointment", "walk_in", "both"]
VALID_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class OpeningDay(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    is_closed: bool = False
    open_time: time | None = None
    close_time: time | None = None

    @model_validator(mode="after")
    def validate_hours(self):
        for value in (self.open_time, self.close_time):
            if value is not None and value.tzinfo is not None:
                raise ValueError("Use Sri Lanka local clock times")
        if self.is_closed:
            self.open_time = self.close_time = None
        elif not self.open_time or not self.close_time or self.open_time >= self.close_time:
            raise ValueError("Closing time must be after opening time")
        return self


class ArtisanBusiness(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    craft_category: str | None = Field(None, min_length=1, max_length=100)
    business_type: str | None = Field(None, min_length=1, max_length=100)
    business_background: str | None = Field(None, max_length=2000)
    artisan_information: str | None = Field(None, max_length=2000)
    phone: str | None = Field(None, pattern=r"^\+?[0-9][0-9 ()-]{6,23}$")
    whatsapp_number: str | None = Field(None, pattern=r"^\+[1-9][0-9]{7,14}$")
    email: EmailStr | None = None
    website_url: AnyHttpUrl | None = None
    social_links: dict[Literal["facebook", "instagram", "tiktok", "youtube"], AnyHttpUrl] = Field(
        default_factory=dict,
    )
    opening_hours: str | None = Field(None, max_length=500)
    business_hours: list[OpeningDay] = Field(default_factory=list, max_length=7)

    @field_validator("website_url", "social_links")
    @classmethod
    def safe_links(cls, value):
        for url in value.values() if isinstance(value, dict) else [value]:
            if url and (url.username or url.password or len(str(url)) > 1000):
                raise ValueError("Use public URLs without embedded credentials")
        return value

    @model_validator(mode="after")
    def distinct_days(self):
        if len({day.day_of_week for day in self.business_hours}) != len(self.business_hours):
            raise ValueError("Each weekday can be configured once")
        self.business_hours.sort(key=lambda day: day.day_of_week)
        return self


class ArtisanImage(BaseModel):
    id: int
    artisan_listing_id: int
    image_url: str
    caption: str | None
    display_order: int
    is_cover: bool
    created_at: datetime


class ArtisanDetails(ArtisanBusiness):
    id: int
    provider_profile_id: int
    title: str
    description: str
    district: str
    city: str
    address: str | None
    latitude: float | None
    longitude: float | None
    price: float
    currency: Literal["LKR"] = "LKR"
    provider_business_name: str
    cover_image_url: str | None
    whatsapp_link: str | None
    is_active: bool
    is_verified: bool
    is_featured: Literal[False] = False
    approval_status: str
    average_rating: float | None = None
    total_reviews: int = 0
    visit_mode: VisitMode = "walk_in"
    opening_days: list[str] | None = None
    opening_time: str | None = None
    closing_time: str | None = None
    visitor_instructions: str | None = None
    images: list[ArtisanImage]
    business_images: list[ArtisanImage]
    created_at: datetime
    updated_at: datetime


class ProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    materials: str | None = Field(None, max_length=500)
    price: Decimal | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    is_active: bool = True


class ProductImage(BaseModel):
    id: int
    showcase_item_id: int
    image_url: str
    caption: str | None
    display_order: int
    is_primary: bool
    created_at: datetime


class ProductDetails(ProductInput):
    id: int
    artisan_listing_id: int
    listing_title: str
    item_type: Literal["product"] = "product"
    currency: Literal["LKR"] = "LKR"
    image_url: str | None
    price: float | None
    is_available: bool
    approval_status: str
    images: list[ProductImage]
    product_images: list[ProductImage]
    created_at: datetime
    updated_at: datetime


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    total_pages: int


class WishlistItem(BaseModel):
    id: int
    artisan_listing_id: int
    user_id: int
    is_available: bool
    listing: ArtisanDetails | None


class WishlistCheck(BaseModel):
    listing_id: int
    is_saved: bool
    wishlist_id: int | None


class ArtisanVisitSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    visit_mode: VisitMode
    opening_days: list[str] | None = None
    opening_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    closing_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    visitor_instructions: str | None = Field(default=None, max_length=500)

    @field_validator("opening_days")
    @classmethod
    def validate_days(cls, value: list[str] | None):
        if value is None:
            return None
        cleaned = []
        for day in value:
            d = day.strip()[:3].title()
            if d not in VALID_WEEKDAYS:
                raise ValueError(f"Invalid day '{day}'. Expected one of {VALID_WEEKDAYS}")
            if d not in cleaned:
                cleaned.append(d)
        return cleaned

    @model_validator(mode="after")
    def validate_walkin_hours(self):
        if self.opening_time and self.closing_time and self.opening_time >= self.closing_time:
            raise ValueError("Closing time must be after opening time")
        if (self.opening_time is None) != (self.closing_time is None):
            raise ValueError("Both opening_time and closing_time must be provided together")
        return self


class ArtisanVisitSettingsResponse(BaseModel):
    listing_id: int
    visit_mode: VisitMode
    opening_days: list[str] | None
    opening_time: str | None
    closing_time: str | None
    visitor_instructions: str | None
    updated_at: datetime


class ArtisanSlotInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_date: date
    start_time: time
    end_time: time
    max_visitors: int = Field(ge=1, le=200)
    is_open: bool = True

    @model_validator(mode="after")
    def validate_times(self):
        if self.start_time.tzinfo is not None or self.end_time.tzinfo is not None:
            raise ValueError("Use Sri Lanka local clock times without timezone offset")
        if self.start_time >= self.end_time:
            raise ValueError("end_time must be after start_time")
        return self


class ArtisanSlotUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_visitors: int | None = Field(default=None, ge=1, le=200)
    is_open: bool | None = None


class ArtisanSlotResponse(BaseModel):
    id: int
    listing_id: int
    slot_date: date
    start_time: str
    end_time: str
    starts_at: datetime
    ends_at: datetime
    max_visitors: int
    booked_visitors: int
    remaining_visitors: int
    is_open: bool
    has_bookings: bool = False


class ArtisanAppointmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_id: int = Field(gt=0)
    visitor_count: int = Field(ge=1, le=50)
    request_key: UUID | None = None


class ArtisanSubscriptionStatus(BaseModel):
    listing_id: int
    visit_mode: VisitMode
    approval_status: str
    is_active: bool
    is_publicly_eligible: bool
    trial_status: Literal["not_started", "active", "exhausted"]
    trial_appointments_completed: int
    trial_appointments_limit: int = 3
    trial_started_at: datetime | None
    trial_expires_at: datetime | None
    subscription_status: Literal["none", "active", "expired"]
    subscription_started_at: datetime | None
    subscription_expires_at: datetime | None
    payment_required: bool
    listing_fee_lkr: Decimal = Decimal("500.00")
    subscription_days: int = 30
    wallet_balance: Decimal


class ArtisanSubscriptionPayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_payment: bool
    request_key: UUID

    @field_validator("request_key", mode="before")
    @classmethod
    def canonical_uuid(cls, value):
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError("Use a lowercase, hyphenated UUID")
        return value
