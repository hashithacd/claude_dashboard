-- name:     daily_conversion_summary
-- purpose:  Per client (license_key) per day execution summary for the last N days (single source for
--           files executed AND page/visit/user metrics; all-client daily files = SUM(files_executed),
--           exact because a file is keyed by license_key + file_name).
-- params:   days=N  (or from_date & to_date)
-- source:   `sgh-ocr-correspondence-htrx`.ocr_mf_pdf_pages, ocr_mf_page_visits
-- origin:   adapted from the user's 5-CTE example (schema `sgh-ocr-correspondence` -> `-htrx`).
-- changes:  (1) pages scanned ONCE into CTE `pg` (original scanned 4-5x); (2) date window replaces
--           ROW_NUMBER top-5; (3) validated visits join only window pages; (4) unique users built
--           from `pg` instead of two more table scans. Same metrics and same test-file filter.
-- perf:     convertedDate unindexed -> single pass over ocr_mf_pdf_pages; visits join uses idx_page_id_primary.
-- created:  2026-10-01
WITH pg AS (
    SELECT p.auto_id, p.license_key, p.file_name, CAST(p.convertedDate AS DATE) AS converted_date,
           p.assignment_status, p.reviewed_page, p.blank_page, p.assignee, p.assigner
    FROM `{schema}`.`ocr_mf_pdf_pages` p
    WHERE p.convertedDate >= '{from_date}'
      AND p.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
      AND LOWER(p.file_name) NOT LIKE '%test%'
),
page_agg AS (
    SELECT license_key, converted_date,
           COUNT(DISTINCT file_name) AS files_executed,
           SUM(assignment_status) AS assigned_page_count,
           COUNT(*)               AS converted_page_count,
           SUM(reviewed_page)     AS reviewed_page_count,
           SUM(blank_page)        AS blank_page_count,
           COUNT(DISTINCT assignee) AS assignee_count,
           COUNT(DISTINCT assigner) AS assigner_count
    FROM pg
    GROUP BY license_key, converted_date
),
validated AS (
    SELECT pg.license_key, pg.converted_date, COUNT(DISTINCT v.auto_id) AS validated_visit_count
    FROM pg
    JOIN `{schema}`.`ocr_mf_page_visits` v
      ON v.page_id = pg.auto_id AND v.is_validated = 1
    GROUP BY pg.license_key, pg.converted_date
),
users AS (
    SELECT license_key, converted_date, COUNT(DISTINCT user_name) AS unique_user_count
    FROM (
        SELECT license_key, converted_date, assignee AS user_name FROM pg WHERE assignee IS NOT NULL
        UNION ALL
        SELECT license_key, converted_date, assigner AS user_name FROM pg WHERE assigner IS NOT NULL
    ) u
    GROUP BY license_key, converted_date
)
SELECT a.license_key, a.converted_date,
       a.files_executed,
       a.assigned_page_count, a.converted_page_count,
       COALESCE(v.validated_visit_count, 0) AS validated_visit_count,
       a.reviewed_page_count, a.blank_page_count,
       a.assignee_count, a.assigner_count,
       COALESCE(u.unique_user_count, 0) AS unique_user_count
FROM page_agg a
LEFT JOIN validated v ON v.license_key = a.license_key AND v.converted_date = a.converted_date
LEFT JOIN users u     ON u.license_key = a.license_key AND u.converted_date = a.converted_date
ORDER BY a.license_key, a.converted_date DESC;
