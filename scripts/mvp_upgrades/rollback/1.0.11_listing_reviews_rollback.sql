-- ============================================================================
-- CeylonGo Academic MVP V1.0.11 Rollback
-- Purpose: Safely revert dbo.listing_reviews and admin_audit_logs extension.
-- ============================================================================

IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'ck_admin_audit_logs_single_subject' AND parent_object_id = OBJECT_ID('dbo.admin_audit_logs')
)
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP CONSTRAINT ck_admin_audit_logs_single_subject;
END;

IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'ck_admin_audit_logs_action' AND parent_object_id = OBJECT_ID('dbo.admin_audit_logs')
)
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP CONSTRAINT ck_admin_audit_logs_action;
END;

DELETE FROM dbo.admin_audit_logs WHERE action = 'review_moderation';

ALTER TABLE dbo.admin_audit_logs WITH CHECK ADD CONSTRAINT ck_admin_audit_logs_action
    CHECK (action IN ('user_status', 'provider_decision', 'listing_decision', 'post_moderation'));

ALTER TABLE dbo.admin_audit_logs WITH CHECK ADD CONSTRAINT ck_admin_audit_logs_single_subject
    CHECK (
        (CASE WHEN subject_user_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_provider_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_listing_id IS NOT NULL THEN 1 ELSE 0 END
         + CASE WHEN subject_post_id IS NOT NULL THEN 1 ELSE 0 END) = 1
    );

IF EXISTS (
    SELECT 1 FROM sys.foreign_keys
    WHERE name = 'fk_admin_audit_logs_review' AND parent_object_id = OBJECT_ID('dbo.admin_audit_logs')
)
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP CONSTRAINT fk_admin_audit_logs_review;
END;

IF COL_LENGTH('dbo.admin_audit_logs', 'subject_review_id') IS NOT NULL
BEGIN
    ALTER TABLE dbo.admin_audit_logs DROP COLUMN subject_review_id;
END;

IF OBJECT_ID('dbo.listing_reviews', 'U') IS NOT NULL
BEGIN
    DROP TABLE dbo.listing_reviews;
END;

DELETE FROM dbo.mvp_schema_versions WHERE version = '1.0.11';
