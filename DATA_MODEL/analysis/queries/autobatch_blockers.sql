-- name:     autobatch_blockers
-- purpose:  Why validated visits are NOT in an AUTO batch: one 0/1 flag per auto-batch gate, per client, split by who validated
--           (actual LLM validated or not) and by where the visit ended up (AUTO batch / other batch / no batch).
-- params:   from_date & to_date (window on summary convertedDate), schema
-- gates:    backend rule `AutomatedBatchCreationService.get_validated_transactions_for_auto_batch` (sgh-ml-ocr-service):
--             validated, no batch, not escalated, icn / reason_code / carrier_code_list present (not NULL, '' or 'null'),
--             assignee blank. Then post_scrubbing_batch_processor keeps only (carrier, reason) combinations >= 90% (not a field gate, not here).
--           flags below are read from ocr_mf_transaction_summary (the table the gate query reads). ICN only as a presence test (guardrail).
--           remark / posting address are NOT gates; they are shown as extra "missing information" signals.
-- caveat:   flags are a snapshot at ETL time. A visit batched as AUTO had its assignee set to the system user by the batching step,
--           so assignee_type is only meaningful for visits outside an AUTO batch (system = SYSTEM_USER_ID of the backend, human = any other user).
-- created:  2026-11-09
SELECT omts.license_key,
       CASE WHEN lc.auto_id IS NOT NULL THEN 'LLM validated' ELSE 'Not LLM validated' END AS llm_confirmed,
       COALESCE(v.validation_type, 'UNKNOWN') AS validation_type,
       CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NO BATCH'
            WHEN v.batch_type = 'AUTO' THEN 'AUTO BATCH' ELSE 'OTHER BATCH' END AS placement,
       CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 1 ELSE 0 END AS icn_missing,
       CASE WHEN omts.reason_code IS NULL OR omts.reason_code IN ('', 'null', '-') THEN 1 ELSE 0 END AS reason_missing,
       CASE WHEN omts.carrier_code_list IS NULL OR omts.carrier_code_list IN ('', 'null', '-') THEN 1 ELSE 0 END AS carrier_missing,
       CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 1 ELSE 0 END AS remark_missing,
       CASE WHEN omts.current_posting_address IS NULL OR omts.current_posting_address IN ('', 'null') THEN 1 ELSE 0 END AS address_missing,
       CASE WHEN COALESCE(omts.is_escalated, 0) <> 0 THEN 1 ELSE 0 END AS escalated,
       CASE WHEN omts.assignee IS NULL OR omts.assignee = '' THEN 'blank' WHEN omts.assignee = 'system.user@synergenhealth.com' THEN 'system' ELSE 'human' END AS assignee_type,
       COUNT(*) AS visits
FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
LEFT JOIN `{schema}`.`ocr_mf_pdf_pages` p
       ON p.license_key = omts.license_key AND p.file_name = omts.file_name AND p.page_number = omts.page_number
LEFT JOIN `{schema}`.`ocr_mf_page_visits` v
       ON v.page_id = p.auto_id AND v.visit_number = omts.visit_number AND v.is_validated = 1
LEFT JOIN `{schema}`.`ocr_mf_page_visits` lc
       ON lc.auto_id = v.auto_id AND lc.llm_validation_confirmation = 1 AND lc.llm_validated_visit = lc.visit_number
WHERE omts.license_key IS NOT NULL
  AND omts.is_validated = 1
  AND omts.convertedDate >= '{from_date}'
  AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
  AND LOWER(omts.file_name) NOT LIKE '%test%'
GROUP BY omts.license_key,
         CASE WHEN lc.auto_id IS NOT NULL THEN 'LLM validated' ELSE 'Not LLM validated' END,
         COALESCE(v.validation_type, 'UNKNOWN'),
         CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NO BATCH'
              WHEN v.batch_type = 'AUTO' THEN 'AUTO BATCH' ELSE 'OTHER BATCH' END,
         CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 1 ELSE 0 END,
         CASE WHEN omts.reason_code IS NULL OR omts.reason_code IN ('', 'null', '-') THEN 1 ELSE 0 END,
         CASE WHEN omts.carrier_code_list IS NULL OR omts.carrier_code_list IN ('', 'null', '-') THEN 1 ELSE 0 END,
         CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 1 ELSE 0 END,
         CASE WHEN omts.current_posting_address IS NULL OR omts.current_posting_address IN ('', 'null') THEN 1 ELSE 0 END,
         CASE WHEN COALESCE(omts.is_escalated, 0) <> 0 THEN 1 ELSE 0 END,
         CASE WHEN omts.assignee IS NULL OR omts.assignee = '' THEN 'blank' WHEN omts.assignee = 'system.user@synergenhealth.com' THEN 'system' ELSE 'human' END
