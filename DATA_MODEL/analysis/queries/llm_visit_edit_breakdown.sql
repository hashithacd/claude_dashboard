-- name:     llm_visit_edit_breakdown (variant of llm_visit_user_edits.sql: adds posted status, escalation history, system re-validation)
-- purpose:  For validated visits: did the LLM do the initial validation, did a person then edit the visit, how many edit events,
--           were the LLM's reason / remark codes kept, and which auto-batch gate fields are missing. Per client and placement.
-- params:   from_date & to_date (window on summary convertedDate), schema
-- source:   ocr_mf_transaction_summary -> ocr_mf_pdf_pages -> ocr_mf_page_visits (+ llm-confirmed copy) -> visit_audit_history_log.
-- audit:    visit_audit_history_log rows: validation_type INITIAL_VALIDATION (actor system.user@... = the LLM / system, or a person who
--           validated first) and MANUAL (a person saved an edit). Only EXISTENCE and COUNT of entries are read; data_value (what changed)
--           is denied by the guardrails, so the number of changed FIELDS is not available: manual_edits (events) is the proxy.
--           The log starts 2026-09-04 (system entries from 2026-09-08): use from_date >= 2026-09-08. audit_found = 0 means no log entry
--           matched (join on file_name varchar(45) may truncate long names: counted, not hidden).
-- codes:    reason_state / remark_state compare the LLM-identified code with the final one on page_visits (kept = LLM code is in the final
--           list, changed = it is not, no_llm_code = the LLM gave none). Multi-code finals match if any code matches (FIND_IN_SET).
-- flags:    icn_missing (presence test only), remark_missing, payment_missing (payment_code blank), reason_missing, carrier_missing, escalated, assignee_type: as in autobatch_blockers.sql.
-- extra:    posted = visit's batch (page_visits.current_batch_id) is POSTED; ever_escalated = summary has an escalation batch / category
--           (or is escalated now); sys_validations = count of system INITIAL_VALIDATION entries (2+ = the LLM validated it again);
--           icn_present / remark_present / payment_present = state at ETL time.
-- created:  2026-11-09
SELECT x.license_key, x.llm_confirmed, x.placement, x.posted, x.ever_escalated, x.sys_validations, x.icn_present, x.remark_present, x.payment_present, x.audit_found, x.sys_initial, x.human_initial,
       CASE WHEN x.manual_edits >= 3 THEN '3+' ELSE CAST(x.manual_edits AS CHAR) END AS manual_edits,
       x.reason_state, x.remark_state, x.icn_missing, x.remark_missing, x.payment_missing, x.reason_missing, x.carrier_missing, x.escalated, x.assignee_type,
       COUNT(*) AS visits
FROM (
    SELECT omts.auto_id, omts.license_key,
           CASE WHEN lc.auto_id IS NOT NULL THEN 'LLM validated' ELSE 'Not LLM validated' END AS llm_confirmed,
           CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NO BATCH'
                WHEN v.batch_type = 'AUTO' THEN 'AUTO BATCH' ELSE 'OTHER BATCH' END AS placement,
           CASE WHEN COUNT(h.auto_id) > 0 THEN 1 ELSE 0 END AS audit_found,
           CASE WHEN SUM(h.validation_type = 'INITIAL_VALIDATION' AND h.changed_by = 'system.user@synergenhealth.com') > 0 THEN 1 ELSE 0 END AS sys_initial,
           CASE WHEN SUM(h.validation_type = 'INITIAL_VALIDATION' AND h.changed_by <> 'system.user@synergenhealth.com') > 0 THEN 1 ELSE 0 END AS human_initial,
           COALESCE(SUM(h.validation_type = 'MANUAL'), 0) AS manual_edits,
           CASE WHEN v.llm_identified_reason_code IS NULL OR v.llm_identified_reason_code IN ('', '-') THEN 'no_llm_code'
                WHEN v.reason_code IS NOT NULL AND v.reason_code NOT IN ('', '-') AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0 THEN 'kept'
                ELSE 'changed' END AS reason_state,
           CASE WHEN v.llm_identified_remark_code IS NULL OR v.llm_identified_remark_code IN ('', '-') THEN 'no_llm_code'
                WHEN v.remark_codes_list IS NOT NULL AND v.remark_codes_list NOT IN ('', '-') AND FIND_IN_SET(v.llm_identified_remark_code, v.remark_codes_list) > 0 THEN 'kept'
                ELSE 'changed' END AS remark_state,
           CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 1 ELSE 0 END AS icn_missing,
           CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 1 ELSE 0 END AS remark_missing,
           CASE WHEN omts.payment_code IS NULL OR omts.payment_code IN ('', 'null', '-') THEN 1 ELSE 0 END AS payment_missing,
           CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 0 ELSE 1 END AS icn_present,
           CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 0 ELSE 1 END AS remark_present,
           CASE WHEN omts.payment_code IS NULL OR omts.payment_code IN ('', 'null', '-') THEN 0 ELSE 1 END AS payment_present,
           CASE WHEN b.current_batch_status = 'POSTED' THEN 1 ELSE 0 END AS posted,
           CASE WHEN COALESCE(omts.is_escalated, 0) <> 0 OR (omts.escalation_batch_id IS NOT NULL AND omts.escalation_batch_id <> '')
                     OR (omts.escalation_category IS NOT NULL AND omts.escalation_category <> '') THEN 1 ELSE 0 END AS ever_escalated,
           CASE WHEN SUM(h.validation_type = 'INITIAL_VALIDATION' AND h.changed_by = 'system.user@synergenhealth.com') >= 2 THEN '2+' ELSE '1' END AS sys_validations,
           CASE WHEN omts.reason_code IS NULL OR omts.reason_code IN ('', 'null', '-') THEN 1 ELSE 0 END AS reason_missing,
           CASE WHEN omts.carrier_code_list IS NULL OR omts.carrier_code_list IN ('', 'null', '-') THEN 1 ELSE 0 END AS carrier_missing,
           CASE WHEN COALESCE(omts.is_escalated, 0) <> 0 THEN 1 ELSE 0 END AS escalated,
           CASE WHEN omts.assignee IS NULL OR omts.assignee = '' THEN 'blank'
                WHEN omts.assignee = 'system.user@synergenhealth.com' THEN 'system' ELSE 'human' END AS assignee_type
    FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
    LEFT JOIN `{schema}`.`ocr_mf_pdf_pages` p
           ON p.license_key = omts.license_key AND p.file_name = omts.file_name AND p.page_number = omts.page_number
    LEFT JOIN `{schema}`.`ocr_mf_page_visits` v
           ON v.page_id = p.auto_id AND v.visit_number = omts.visit_number AND v.is_validated = 1
    LEFT JOIN `{schema}`.`ocr_mf_page_visits` lc
           ON lc.auto_id = v.auto_id AND lc.llm_validation_confirmation = 1 AND lc.llm_validated_visit = lc.visit_number
    LEFT JOIN `{schema}`.`ocr_mf_batch_current_status` b ON b.batch_id = v.current_batch_id
    LEFT JOIN `{schema}`.`visit_audit_history_log` h
           ON h.license_key = omts.license_key AND h.file_name = omts.file_name AND h.page_number = omts.page_number
          AND h.visit_number = omts.visit_number AND h.log_timestamp >= '2026-09-04'
    WHERE omts.license_key IS NOT NULL
      AND omts.is_validated = 1
      AND omts.convertedDate >= '{from_date}'
      AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
      AND LOWER(omts.file_name) NOT LIKE '%test%'
    GROUP BY omts.auto_id, v.auto_id, lc.auto_id, b.batch_id
) x
GROUP BY x.license_key, x.llm_confirmed, x.placement, x.posted, x.ever_escalated, x.sys_validations, x.icn_present, x.remark_present, x.payment_present, x.audit_found, x.sys_initial, x.human_initial,
         CASE WHEN x.manual_edits >= 3 THEN '3+' ELSE CAST(x.manual_edits AS CHAR) END,
         x.reason_state, x.remark_state, x.icn_missing, x.remark_missing, x.payment_missing, x.reason_missing, x.carrier_missing, x.escalated, x.assignee_type
