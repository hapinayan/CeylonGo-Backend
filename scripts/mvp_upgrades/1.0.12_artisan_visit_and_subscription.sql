-- ============================================================================
-- CeylonGo Academic MVP V1.0.12 Upgrade
-- Purpose:
--   1. Create dbo.artisan_listing_settings for Artisan visit modes, structured
--      opening hours, visitor instructions, per-listing free trial tracking,
--      and 30-day paid subscription state.
--   2. Backfill existing Artisan listings safely with default 'walk_in' mode
--      and a fresh 30-day trial for currently published listings (without
--      fabricating opening hours).
--   3. Extend dbo.wallet_transactions with listing_id and 'artisan_listing_fee'
--      support for LKR 500 Artisan listing subscriptions.
-- ============================================================================

SET XACT_ABORT ON;

-- Step 1: Create dbo.artisan_listing_settings
IF OBJECT_ID('dbo.artisan_listing_settings', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.artisan_listing_settings (
        listing_id BIGINT NOT NULL
            CONSTRAINT pk_artisan_listing_settings PRIMARY KEY CLUSTERED
            CONSTRAINT fk_artisan_listing_settings_listing REFERENCES dbo.listings(id),
        visit_mode VARCHAR(32) NOT NULL
            CONSTRAINT df_artisan_visit_mode DEFAULT 'walk_in',
        opening_days NVARCHAR(200) NULL,
        opening_time VARCHAR(10) NULL,
        closing_time VARCHAR(10) NULL,
        visitor_instructions NVARCHAR(500) NULL,
        trial_started_at DATETIME2(3) NULL,
        trial_expires_at DATETIME2(3) NULL,
        trial_appointments_completed INT NOT NULL
            CONSTRAINT df_artisan_trial_appts DEFAULT 0,
        subscription_started_at DATETIME2(3) NULL,
        subscription_expires_at DATETIME2(3) NULL,
        created_at DATETIME2(3) NOT NULL
            CONSTRAINT df_artisan_settings_created DEFAULT SYSUTCDATETIME(),
        updated_at DATETIME2(3) NOT NULL
            CONSTRAINT df_artisan_settings_updated DEFAULT SYSUTCDATETIME(),
        CONSTRAINT ck_artisan_visit_mode CHECK (visit_mode IN ('appointment', 'walk_in', 'both')),
        CONSTRAINT ck_artisan_trial_appts CHECK (trial_appointments_completed >= 0)
    );

    CREATE NONCLUSTERED INDEX ix_artisan_settings_expiry
        ON dbo.artisan_listing_settings (visit_mode, trial_expires_at, subscription_expires_at);
END;
GO

-- Step 2: Backfill existing Artisan listings (preserving all existing data; no fabricated hours)
INSERT INTO dbo.artisan_listing_settings (
    listing_id,
    visit_mode,
    opening_days,
    opening_time,
    closing_time,
    visitor_instructions,
    trial_started_at,
    trial_expires_at,
    trial_appointments_completed
)
SELECT
    l.id,
    'walk_in',
    NULL,
    NULL,
    NULL,
    NULL,
    CASE WHEN l.approval_status = 'approved' AND l.is_active = 1 THEN SYSUTCDATETIME() ELSE NULL END,
    CASE WHEN l.approval_status = 'approved' AND l.is_active = 1 THEN DATEADD(DAY, 30, SYSUTCDATETIME()) ELSE NULL END,
    0
FROM dbo.listings l
WHERE l.category = 'artisan'
  AND NOT EXISTS (
      SELECT 1 FROM dbo.artisan_listing_settings s WHERE s.listing_id = l.id
  );
GO

-- Step 3: Extend dbo.wallet_transactions for Artisan listing subscription fees
IF COL_LENGTH('dbo.wallet_transactions', 'listing_id') IS NULL
BEGIN
    ALTER TABLE dbo.wallet_transactions
        ADD listing_id BIGINT NULL
            CONSTRAINT fk_wallet_tx_listing REFERENCES dbo.listings(id);
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = 'ix_wallet_tx_listing_created' AND object_id = OBJECT_ID('dbo.wallet_transactions')
)
BEGIN
    CREATE NONCLUSTERED INDEX ix_wallet_tx_listing_created
        ON dbo.wallet_transactions (listing_id, created_at DESC)
        WHERE listing_id IS NOT NULL;
END;
GO

IF EXISTS (
    SELECT 1 FROM sys.check_constraints
    WHERE name = 'ck_wallet_transaction_shape' AND parent_object_id = OBJECT_ID('dbo.wallet_transactions')
)
BEGIN
    ALTER TABLE dbo.wallet_transactions DROP CONSTRAINT ck_wallet_transaction_shape;
END;
GO

ALTER TABLE dbo.wallet_transactions WITH CHECK ADD CONSTRAINT ck_wallet_transaction_shape
    CHECK (
        (
            [transaction_type]='top_up'
            AND [booking_id] IS NULL
            AND [listing_id] IS NULL
            AND [request_key] IS NOT NULL
            AND [amount]>(0)
            AND [booking_amount] IS NULL
            AND [commission_rate] IS NULL
            AND [deduction_id] IS NULL
            AND [simulate_outcome] IS NOT NULL
            AND (
                ([simulate_outcome]='success' AND round([balance_after]-[balance_before],(2))=[amount])
                OR ([simulate_outcome]='failure' AND [balance_after]=[balance_before])
            )
        )
        OR (
            [transaction_type]='artisan_listing_fee'
            AND [booking_id] IS NULL
            AND [listing_id] IS NOT NULL
            AND [request_key] IS NOT NULL
            AND [amount]=(500.00)
            AND round([balance_before]-[balance_after],(2))=(500.00)
            AND [booking_amount] IS NULL
            AND [commission_rate] IS NULL
            AND [deduction_id] IS NULL
            AND [simulate_outcome] IS NULL
        )
        OR (
            [booking_id] IS NOT NULL
            AND [listing_id] IS NULL
            AND [request_key] IS NULL
            AND [booking_amount] IS NOT NULL
            AND [booking_amount]>=(0)
            AND [commission_rate] IS NOT NULL
            AND [simulate_outcome] IS NULL
            AND (
                ([transaction_type]='free_booking' AND [amount]=(0) AND [commission_rate]=(0) AND [balance_before]=[balance_after] AND [deduction_id] IS NULL)
                OR ([transaction_type]='commission_deduction' AND [commission_rate]=(0.10) AND round([balance_before]-[balance_after],(2))=[amount] AND [deduction_id] IS NULL)
                OR ([transaction_type]='commission_refund' AND [commission_rate]=(0.10) AND round([balance_after]-[balance_before],(2))=[amount] AND [deduction_id] IS NOT NULL)
            )
        )
    );
GO
