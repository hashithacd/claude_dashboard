-- name:     validated_visits_daily
-- purpose:  Validated visit counts per client per converted date x deposit date x PMS update status x validation type.
--           The dashboard switches between converted_date and deposit_date as the global date axis and splits by validation_type.
-- params:   from_date & to_date (window on convertedDate), schema
-- source:   `{schema}`.ocr_mf_transaction_summary (one row = visit x page group; validated_visits counts rows),
--           validation_type from ocr_mf_page_visits via ocr_mf_pdf_pages
-- changes:  adapted from `SELECT omts.* ... WHERE is_validated = 1`: aggregate-only (no PHI columns), test files excluded,
--           date window added so the ETL stays incremental. Optimised: the window and is_validated filters sit on the summary
--           table (driving side), pdf_pages is reached on its unique key (license_key, file_name, page_number) and page_visits on
--           its page_id index, so only window rows are touched. visit_number is used only as a JOIN key (guardrail exception).
--           LEFT JOINs keep totals identical to the summary table (unmatched -> validation_type 'UNKNOWN').
-- created:  2026-10-16
SELECT omts.license_key,
       CAST(omts.convertedDate AS DATE) AS converted_date,
       omts.deposit_date                AS deposit_date,
       COALESCE(omts.pms_update_status, 'UNKNOWN') AS pms_update_status,
       COALESCE(v.validation_type, 'UNKNOWN')      AS validation_type,
       CASE WHEN omts.current_batch_id IS NULL OR TRIM(omts.current_batch_id) = '' THEN 'Not in batch'
            ELSE 'In batch' END                    AS batch_status,
       COUNT(*)                       AS validated_visits
FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
LEFT JOIN `{schema}`.`ocr_mf_pdf_pages` p
       ON p.license_key = omts.license_key AND p.file_name = omts.file_name AND p.page_number = omts.page_number
LEFT JOIN `{schema}`.`ocr_mf_page_visits` v
       ON v.page_id = p.auto_id AND v.visit_number = omts.visit_number AND v.is_validated = 1
WHERE omts.license_key IS NOT NULL
  AND omts.is_validated = 1
  AND omts.convertedDate >= '{from_date}'
  AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
  AND LOWER(omts.file_name) NOT LIKE '%test%'
GROUP BY omts.license_key, CAST(omts.convertedDate AS DATE), omts.deposit_date,
         COALESCE(omts.pms_update_status, 'UNKNOWN'), COALESCE(v.validation_type, 'UNKNOWN'),
         CASE WHEN omts.current_batch_id IS NULL OR TRIM(omts.current_batch_id) = '' THEN 'Not in batch' ELSE 'In batch' END
