# CeylonGo — QA Listings Unpublishing Execution & Verification Evidence (2026-12-09)

**Target Instance:** `VISHNUGA-KAJARASH\SQLEXPRESS` (`.\SQLEXPRESS`)  
**Target Database:** `CeylonGoDB`  
**Target IDs:** `229, 230, 231, 232, 233, 234, 235, 239, 240, 241, 243, 247`

---

## 1. Pre-Execution Checks
- **Backup Verified:** `C:\Program Files\Microsoft SQL Server\MSSQL17.SQLEXPRESS\MSSQL\Backup\CeylonGoDB_pre_QA_unpublish_20261209.bak`  
  `RESTORE VERIFYONLY ... WITH CHECKSUM` → `The backup set on file 1 is valid.`
- **Preflight State:** `TARGET_COUNT=12` (all `[QA-SP]`, `approval_status='approved'`, `is_active=1`), `ACTIVE_BOOKINGS=0` (`pending`/`confirmed`).

---

## 2. Executed Transaction SQL
```sql
BEGIN TRANSACTION;

UPDATE dbo.listings
SET is_active = 0,
    updated_at = SYSUTCDATETIME()
WHERE id IN (229, 230, 231, 232, 233, 234, 235, 239, 240, 241, 243, 247)
  AND approval_status = 'approved'
  AND is_active = 1;

IF @@ROWCOUNT <> 12
BEGIN
    ROLLBACK TRANSACTION;
    THROW 50001, 'Expected exactly 12 [QA-SP] listings to be unpublished; transaction rolled back.', 1;
END

COMMIT TRANSACTION;
```
**Result:** `(12 rows affected)` — committed cleanly (`exit code 0`).

---

## 3. Post-Execution Verification
- **All 12 Target Listings (`is_active = 0`, `approval_status = 'approved'`):** Confirmed for IDs `229, 230, 231, 232, 233, 234, 235, 239, 240, 241, 243, 247`.
- **Listing Counts (`approval_status = 'approved' AND is_active = 1`):**
  - Total public listings: **`216`** (before: `228`)
  - `[DEMO]` public listings: **`120`** (unchanged)
  - `[DEMO-P2]` public listings: **`94`** (unchanged)
  - `[QA-SP]` public listings: **`0`** (before: `12`)
- **Historical Related Records Preserved:**
  - `bookings`: `7`
  - `booking_payments`: `7`
  - `listing_reviews`: `1`
  - `wallet_transactions`: `1`
  - `listing_media`: `12`
  - `listing_verification`: `12`
  - `artisan_listing_settings`: `3`
  - `admin_audit_logs`: `16`

---

## 4. Rollback SQL (Not Executed)
```sql
BEGIN TRANSACTION;

UPDATE dbo.listings
SET is_active = 1,
    updated_at = SYSUTCDATETIME()
WHERE id IN (229, 230, 231, 232, 233, 234, 235, 239, 240, 241, 243, 247)
  AND approval_status = 'approved'
  AND is_active = 0;

IF @@ROWCOUNT <> 12
BEGIN
    ROLLBACK TRANSACTION;
    THROW 50002, 'Expected exactly 12 [QA-SP] listings to be republished; transaction rolled back.', 1;
END

COMMIT TRANSACTION;
```
