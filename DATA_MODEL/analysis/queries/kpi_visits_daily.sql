-- name:     kpi_visits_daily
-- purpose:  KPI funnel inputs following the data rules in .claude/skills/kpi-funnel/SKILL.md:
--           validated visits per client per converted day, split by validation type, actual-LLM confirmation,
--           batch membership (page_visits.current_batch_id) and posting type (page_visits.batch_type).
-- params:   from_date & to_date (window on summary convertedDate), schema
-- source:   `{schema}`.ocr_mf_transaction_summary (one row = validated visit x page group; counts rows)
--           -> ocr_mf_pdf_pages (unique key license_key,file_name,page_number) -> ocr_mf_page_visits (page_id index)
-- rules:    validation status / type, LLM confirmation, current_batch_id and batch_type come from ocr_mf_page_visits.
--           actual LLM validated = llm_validation_confirmation = 1 AND llm_validated_visit = visit_number, whatever the
--             validation_type (the visit_number comparison lives in a JOIN ... ON: guardrail JOIN_KEY_ONLY).
--           in batch = page_visits.current_batch_id not null and not blank.
--           posting_type: in batch AND batch_type = 'AUTO' -> 'AUTO'; in batch otherwise -> 'MANUAL'; not in batch -> 'NOT IN BATCH'.
--           batch_status = ocr_mf_batch_current_status.current_batch_status of the visit's batch (join on batch_id = current_batch_id,
--             inferred link). Only POSTED batches count as posted; PENDING_APPROVAL (AUTO audit) is not posted yet.
-- caveat:   page_visits.current_batch_id is empty for Jun-Jul 2026 and partial in Aug (measured 2026-10-19), so batch-based
--           KPIs are only valid from 2026-09-01 (dashboard clamps).
-- created:  2026-10-19
SELECT omts.license_key,
       CAST(omts.convertedDate AS DATE) AS converted_date,
       omts.deposit_date                AS deposit_date,
       COALESCE(v.validation_type, 'UNKNOWN') AS validation_type,
       CASE WHEN lc.auto_id IS NOT NULL THEN 'Yes' ELSE 'No' END AS llm_confirmed,
       CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NOT IN BATCH'
            WHEN v.batch_type = 'AUTO' THEN 'AUTO'
            ELSE 'MANUAL' END AS posting_type,
       COALESCE(b.current_batch_status, 'NO BATCH') AS batch_status,
       COUNT(*) AS validated_visits
FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
LEFT JOIN `{schema}`.`ocr_mf_pdf_pages` p
       ON p.license_key = omts.license_key AND p.file_name = omts.file_name AND p.page_number = omts.page_number
LEFT JOIN `{schema}`.`ocr_mf_page_visits` v
       ON v.page_id = p.auto_id AND v.visit_number = omts.visit_number AND v.is_validated = 1
LEFT JOIN `{schema}`.`ocr_mf_page_visits` lc
       ON lc.auto_id = v.auto_id AND lc.llm_validation_confirmation = 1 AND lc.llm_validated_visit = lc.visit_number
LEFT JOIN `{schema}`.`ocr_mf_batch_current_status` b
       ON b.batch_id = v.current_batch_id
WHERE omts.license_key IS NOT NULL
  AND omts.is_validated = 1
  AND omts.convertedDate >= '{from_date}'
  AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
  AND LOWER(omts.file_name) NOT LIKE '%test%'
GROUP BY omts.license_key, CAST(omts.convertedDate AS DATE), omts.deposit_date, COALESCE(v.validation_type, 'UNKNOWN'),
         CASE WHEN lc.auto_id IS NOT NULL THEN 'Yes' ELSE 'No' END,
         CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NOT IN BATCH'
              WHEN v.batch_type = 'AUTO' THEN 'AUTO'
              ELSE 'MANUAL' END,
         COALESCE(b.current_batch_status, 'NO BATCH')
