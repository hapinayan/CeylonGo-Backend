-- ============================================================================
-- CeylonGo Academic MVP V1.0.12 Rollback
-- Reverts V1.0.12 changes safely without touching unrelated tables or records.
-- Note: Fails if 'artisan_listing_fee' rows exist in dbo.wallet_transactions
-- unless removed/archived first.
-- ============================================================================

SET XACT_ABORT ON;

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
            [booking_id] IS NOT NULL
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

IF EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = 'ix_wallet_tx_listing_created' AND object_id = OBJECT_ID('dbo.wallet_transactions')
)
BEGIN
    DROP INDEX ix_wallet_tx_listing_created ON dbo.wallet_transactions;
END;
GO

IF EXISTS (
    SELECT 1 FROM sys.foreign_keys
    WHERE name = 'fk_wallet_tx_listing' AND parent_object_id = OBJECT_ID('dbo.wallet_transactions')
)
BEGIN
    ALTER TABLE dbo.wallet_transactions DROP CONSTRAINT fk_wallet_tx_listing;
END;
GO

IF COL_LENGTH('dbo.wallet_transactions', 'listing_id') IS NOT NULL
BEGIN
    ALTER TABLE dbo.wallet_transactions DROP COLUMN listing_id;
END;
GO

IF OBJECT_ID('dbo.artisan_listing_settings', 'U') IS NOT NULL
BEGIN
    DROP TABLE dbo.artisan_listing_settings;
END;
GO
