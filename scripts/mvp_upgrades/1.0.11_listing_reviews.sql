-- ============================================================================
-- CeylonGo Academic MVP V1.0.11 Upgrade
-- Purpose:
--   1. Create unified dbo.listing_reviews table for verified booking-based
--      traveler ratings and reviews across all 5 bookable service categories
--      (homestay, adventure, guide, bike, bicycle).
--   2. Extend dbo.admin_audit_logs to log review moderation actions.
-- ============================================================================

-- Step 1: Create dbo.listing_reviews
IF OBJECT_ID('dbo.listing_reviews', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.listing_reviews (
        id BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT pk_listing_reviews PRIMARY KEY CLUSTERED,
        booking_id BIGINT NOT NULL CONSTRAINT fk_listing_reviews_booking REFERENCES dbo.bookings(id),
        listing_id BIGINT NOT NULL CONSTRAINT fk_listing_reviews_listing REFERENCES dbo.listings(id),
        traveler_id BIGINT NOT NULL CONSTRAINT fk_listing_reviews_traveler REFERENCES dbo.users(id),
        rating SMALLINT NOT NULL,
        comment NVARCHAR(500) NULL,
        status VARCHAR(16) NOT NULL CONSTRAINT df_listing_reviews_status DEFAULT 'published',
        created_at DATETIME2(3) NOT NULL CONSTRAINT df_listing_reviews_created_at DEFAULT SYSUTCDATETIME(),
        updated_at DATETIME2(3) NOT NULL CONSTRAINT df_listing_reviews_updated_at DEFAULT SYSUTCDATETIME(),
        moderated_by BIGINT NULL CONSTRAINT fk_listing_reviews_moderated_by REFERENCES dbo.users(id),
        moderated_at DATETIME2(3) NULL,
        moderation_reason NVARCHAR(500) NULL,
        CONSTRAINT uq_listing_reviews_booking UNIQUE NONCLUSTERED (booking_id),
        CONSTRAINT ck_listing_reviews_rating CHECK (rating >= 1 AND rating <= 5),
        CONSTRAINT ck_listing_reviews_status CHECK (status IN ('published', 'hidden', 'withdrawn'))
    );

    CREATE NONCLUSTERED INDEX ix_listing_reviews_listing_status_created
        ON dbo.listing_reviews (listing_id, status, created_at DESC);

    CREATE NONCLUSTERED INDEX ix_listing_reviews_traveler_created
        ON dbo.listing_reviews (traveler_id, created_at DESC);

    CREATE NONCLUSTERED INDEX ix_listing_reviews_status_created
        ON dbo.listing_reviews (status, created_at DESC);
END;

-- Step 2: Extend dbo.admin_audit_logs for review moderation
IF COL_LENGTH('dbo.admin_audit_logs', 'subject_review_id') IS NULL
BEGIN
    ALTER TABLE dbo.admin_audit_logs
        ADD subject_review_id BIGINT NULL
            CONSTRAINT fk_admin_audit_logs_review REFERENCES dbo.listing_reviews(id);
END;

IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'ck_admin_audit_logs_action' AND parent_object_id = OBJECT_ID('dbo.admin_audit_logs')
)
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP CONSTRAINT ck_admin_audit_logs_action;
END;

ALTER TABLE dbo.admin_audit_logs WITH CHECK ADD CONSTRAINT ck_admin_audit_logs_action
    CHECK (action IN ('user_status', 'provider_decision', 'listing_decision', 'post_moderation', 'review_moderation'));
GO

IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'ck_admin_audit_logs_single_subject' AND parent_object_id = OBJECT_ID('dbo.admin_audit_logs')
)
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP CONSTRAINT ck_admin_audit_logs_single_subject;
END;

ALTER TABLE dbo.admin_audit_logs WITH CHECK ADD CONSTRAINT ck_admin_audit_logs_single_subject
    CHECK (
        (CASE WHEN subject_user_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_provider_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_listing_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_post_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_review_id IS NOT NULL THEN 1 ELSE 0 END) = 1
    );
