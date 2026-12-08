-- ============================================================================
-- Targeted Rollback for Academic MVP Demo Reviews
-- Deletes ONLY the [DEMO REVIEW] rows inserted by scripts/seed_demo_reviews.py
-- for the 19 demo booking IDs. Preserves all other records.
-- ============================================================================

DELETE FROM dbo.listing_reviews
WHERE booking_id IN (
    2, 3, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 79, 80, 81, 82
)
AND comment LIKE N'[[]DEMO REVIEW]%';
