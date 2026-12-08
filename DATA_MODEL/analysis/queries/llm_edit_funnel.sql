-- name:     llm_edit_funnel
-- purpose:  Auto batch outcomes page, section "LLM validated -> person edited -> posted": every actually-LLM-validated visit with where it
--           ended up (AUTO batch / other batch / none), posted status, assignee type, who validated first, how many person edits, whether the
--           LLM's reason code was kept, auto-batch gate gaps, escalation history, remark / payment presence, and WHICH fields the person changed.
-- params:   from_date & to_date (window on summary convertedDate; floored at 2026-09-08, when the audit log is complete), schema
-- scope:    actually LLM validated = llm_validation_confirmation = 1 AND llm_validated_visit = visit_number (the visit_number comparison
--           lives in the JOIN ON: guardrail JOIN_KEY_ONLY); tests excluded.
-- audit:    visit_audit_history_log: INITIAL_VALIDATION by system.user@... = the LLM / system, MANUAL = a person's save. edits = count of MANUAL
--           entries. Field names only (guardrail exception 2026-11-09): f_<field> = visits where a MANUAL entry changed that field, fields_changed
--           = how many of the tested fields changed, i_<field> = visits whose INITIAL_VALIDATION entry carries that field with a value.
--           audit_found = 0: no log entry matched (join on file_name varchar(45) can truncate).
-- gates:    gate_gap = ICN, reason code or carrier code missing, or escalated now (backend auto-batch gate); icn_missing = ICN part alone;
--           ever_escalated = escalation batch / category / flag on the summary row. ICN only as a presence test.
-- grain:    additive counts (visits, f_*, i_*); roll up in Parquet.
-- created:  2026-11-09
SELECT y.license_key,
       y.converted_date,
       y.deposit_date,
       y.placement,
       y.posted,
       y.assignee_type,
       y.sys_initial,
       y.audit_found,
       y.edits,
       y.reason_state,
       CASE WHEN (y.f_icn + y.f_check_number + y.f_aim + y.f_attention + y.f_time_frame + y.f_wol + y.f_remark_desc + y.f_carrier_code_list + y.f_payment_status + y.f_payment_source + y.f_payment_code + y.f_insurance_type + y.f_insurance_name + y.f_charge_amount + y.f_dos + y.f_member_id + y.f_dob + y.f_group_number + y.f_patient_first_name + y.f_patient_last_name + y.f_reason_remark_by_cpt + y.f_reason_code + y.f_remark_codes_list) >= 4 THEN '4+' ELSE CAST((y.f_icn + y.f_check_number + y.f_aim + y.f_attention + y.f_time_frame + y.f_wol + y.f_remark_desc + y.f_carrier_code_list + y.f_payment_status + y.f_payment_source + y.f_payment_code + y.f_insurance_type + y.f_insurance_name + y.f_charge_amount + y.f_dos + y.f_member_id + y.f_dob + y.f_group_number + y.f_patient_first_name + y.f_patient_last_name + y.f_reason_remark_by_cpt + y.f_reason_code + y.f_remark_codes_list) AS CHAR) END AS fields_changed,
       y.gate_gap,
       y.icn_missing,
       y.ever_escalated,
       y.remark_present,
       y.payment_present,
       COUNT(*) AS visits,
       SUM(y.f_icn) AS f_icn,
       SUM(y.f_check_number) AS f_check_number,
       SUM(y.f_aim) AS f_aim,
       SUM(y.f_attention) AS f_attention,
       SUM(y.f_time_frame) AS f_time_frame,
       SUM(y.f_wol) AS f_wol,
       SUM(y.f_remark_desc) AS f_remark_desc,
       SUM(y.f_carrier_code_list) AS f_carrier_code_list,
       SUM(y.f_payment_status) AS f_payment_status,
       SUM(y.f_payment_source) AS f_payment_source,
       SUM(y.f_payment_code) AS f_payment_code,
       SUM(y.f_insurance_type) AS f_insurance_type,
       SUM(y.f_insurance_name) AS f_insurance_name,
       SUM(y.f_charge_amount) AS f_charge_amount,
       SUM(y.f_dos) AS f_dos,
       SUM(y.f_member_id) AS f_member_id,
       SUM(y.f_dob) AS f_dob,
       SUM(y.f_group_number) AS f_group_number,
       SUM(y.f_patient_first_name) AS f_patient_first_name,
       SUM(y.f_patient_last_name) AS f_patient_last_name,
       SUM(y.f_reason_remark_by_cpt) AS f_reason_remark_by_cpt,
       SUM(y.f_reason_code) AS f_reason_code,
       SUM(y.f_remark_codes_list) AS f_remark_codes_list,
       SUM(y.i_icn) AS i_icn,
       SUM(y.i_check_number) AS i_check_number,
       SUM(y.i_payment_code) AS i_payment_code,
       SUM(y.i_payment_status) AS i_payment_status,
       SUM(y.i_remark_desc) AS i_remark_desc,
       SUM(y.i_carrier_code_list) AS i_carrier_code_list,
       SUM(y.i_insurance_type) AS i_insurance_type
FROM (
    SELECT omts.auto_id, omts.license_key,
           CAST(omts.convertedDate AS DATE) AS converted_date,
           omts.deposit_date AS deposit_date,
           CASE WHEN v.current_batch_id IS NULL OR TRIM(v.current_batch_id) = '' THEN 'NO BATCH'
                WHEN v.batch_type = 'AUTO' THEN 'AUTO BATCH' ELSE 'OTHER BATCH' END AS placement,
           CASE WHEN b.current_batch_status = 'POSTED' THEN 1 ELSE 0 END AS posted,
           CASE WHEN omts.assignee IS NULL OR omts.assignee = '' THEN 'blank'
                WHEN omts.assignee = 'system.user@synergenhealth.com' THEN 'system' ELSE 'human' END AS assignee_type,
           CASE WHEN SUM(h.validation_type = 'INITIAL_VALIDATION' AND h.changed_by = 'system.user@synergenhealth.com') > 0 THEN 1 ELSE 0 END AS sys_initial,
           CASE WHEN COUNT(h.auto_id) > 0 THEN 1 ELSE 0 END AS audit_found,
           CASE WHEN COALESCE(SUM(h.validation_type = 'MANUAL'), 0) >= 3 THEN '3+' ELSE CAST(COALESCE(SUM(h.validation_type = 'MANUAL'), 0) AS CHAR) END AS edits,
           CASE WHEN v.llm_identified_reason_code IS NULL OR v.llm_identified_reason_code IN ('', '-') THEN 'no_llm_code'
                WHEN v.reason_code IS NOT NULL AND v.reason_code NOT IN ('', '-') AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0 THEN 'kept'
                ELSE 'changed' END AS reason_state,
           CASE WHEN (omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null')
                  OR (omts.reason_code IS NULL OR omts.reason_code IN ('', 'null', '-'))
                  OR (omts.carrier_code_list IS NULL OR omts.carrier_code_list IN ('', 'null', '-'))
                  OR COALESCE(omts.is_escalated, 0) <> 0 THEN 1 ELSE 0 END AS gate_gap,
           CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 1 ELSE 0 END AS icn_missing,
           CASE WHEN COALESCE(omts.is_escalated, 0) <> 0 OR (omts.escalation_batch_id IS NOT NULL AND omts.escalation_batch_id <> '')
                     OR (omts.escalation_category IS NOT NULL AND omts.escalation_category <> '') THEN 1 ELSE 0 END AS ever_escalated,
           CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 0 ELSE 1 END AS remark_present,
           CASE WHEN omts.payment_code IS NULL OR omts.payment_code IN ('', 'null', '-') THEN 0 ELSE 1 END AS payment_present,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.icn') OR JSON_SEARCH(h.data_value, 'one', 'icn', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_icn,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.check_number') OR JSON_SEARCH(h.data_value, 'one', 'check_number', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_check_number,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.aim') OR JSON_SEARCH(h.data_value, 'one', 'aim', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_aim,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.attention') OR JSON_SEARCH(h.data_value, 'one', 'attention', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_attention,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.time_frame') OR JSON_SEARCH(h.data_value, 'one', 'time_frame', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_time_frame,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.wol') OR JSON_SEARCH(h.data_value, 'one', 'wol', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_wol,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.remark_desc') OR JSON_SEARCH(h.data_value, 'one', 'remark_desc', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_remark_desc,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.carrier_code_list') OR JSON_SEARCH(h.data_value, 'one', 'carrier_code_list', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_carrier_code_list,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.payment_status') OR JSON_SEARCH(h.data_value, 'one', 'payment_status', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_payment_status,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.payment_source') OR JSON_SEARCH(h.data_value, 'one', 'payment_source', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_payment_source,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.payment_code') OR JSON_SEARCH(h.data_value, 'one', 'payment_code', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_payment_code,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.insurance_type') OR JSON_SEARCH(h.data_value, 'one', 'insurance_type', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_insurance_type,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.insurance_name') OR JSON_SEARCH(h.data_value, 'one', 'insurance_name', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_insurance_name,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.charge_amount') OR JSON_SEARCH(h.data_value, 'one', 'charge_amount', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_charge_amount,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.dos') OR JSON_SEARCH(h.data_value, 'one', 'dos', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_dos,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.member_id') OR JSON_SEARCH(h.data_value, 'one', 'member_id', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_member_id,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.dob') OR JSON_SEARCH(h.data_value, 'one', 'dob', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_dob,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.group_number') OR JSON_SEARCH(h.data_value, 'one', 'group_number', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_group_number,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.patient_first_name') OR JSON_SEARCH(h.data_value, 'one', 'patient_first_name', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_patient_first_name,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.patient_last_name') OR JSON_SEARCH(h.data_value, 'one', 'patient_last_name', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_patient_last_name,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.reason_remark_by_cpt') OR JSON_SEARCH(h.data_value, 'one', 'reason_remark_by_cpt', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_reason_remark_by_cpt,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.reason_code') OR JSON_SEARCH(h.data_value, 'one', 'reason_code', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_reason_code,
           COALESCE(MAX(h.validation_type = 'MANUAL' AND (JSON_CONTAINS_PATH(h.data_value, 'one', '$.remark_codes_list') OR JSON_SEARCH(h.data_value, 'one', 'remark_codes_list', NULL, '$[*].field_key') IS NOT NULL)), 0) AS f_remark_codes_list,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'icn', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_icn,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'check_number', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_check_number,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'payment_code', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_payment_code,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'payment_status', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_payment_status,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'remark_desc', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_remark_desc,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'carrier_code_list', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_carrier_code_list,
           COALESCE(MAX(h.validation_type = 'INITIAL_VALIDATION' AND JSON_SEARCH(h.data_value, 'one', 'insurance_type', NULL, '$[*].field_key') IS NOT NULL), 0) AS i_insurance_type
    FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
    JOIN `{schema}`.`ocr_mf_pdf_pages` p
      ON p.license_key = omts.license_key AND p.file_name = omts.file_name AND p.page_number = omts.page_number
    JOIN `{schema}`.`ocr_mf_page_visits` v
      ON v.page_id = p.auto_id AND v.visit_number = omts.visit_number AND v.is_validated = 1
         AND v.llm_validation_confirmation = 1 AND v.llm_validated_visit = v.visit_number
    LEFT JOIN `{schema}`.`ocr_mf_batch_current_status` b ON b.batch_id = v.current_batch_id
    LEFT JOIN `{schema}`.`visit_audit_history_log` h
           ON h.license_key = omts.license_key AND h.file_name = omts.file_name AND h.page_number = omts.page_number
          AND h.visit_number = omts.visit_number AND h.log_timestamp >= '2026-09-04'
    WHERE omts.license_key IS NOT NULL
      AND omts.is_validated = 1
      AND omts.convertedDate >= CASE WHEN '{from_date}' < '2026-09-08' THEN '2026-09-08' ELSE '{from_date}' END
      AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
      AND LOWER(omts.file_name) NOT LIKE '%test%'
    GROUP BY omts.auto_id, v.auto_id, b.batch_id
) y
GROUP BY y.license_key,
         y.converted_date,
         y.deposit_date,
         y.placement,
         y.posted,
         y.assignee_type,
         y.sys_initial,
         y.audit_found,
         y.edits,
         y.reason_state,
         CASE WHEN (y.f_icn + y.f_check_number + y.f_aim + y.f_attention + y.f_time_frame + y.f_wol + y.f_remark_desc + y.f_carrier_code_list + y.f_payment_status + y.f_payment_source + y.f_payment_code + y.f_insurance_type + y.f_insurance_name + y.f_charge_amount + y.f_dos + y.f_member_id + y.f_dob + y.f_group_number + y.f_patient_first_name + y.f_patient_last_name + y.f_reason_remark_by_cpt + y.f_reason_code + y.f_remark_codes_list) >= 4 THEN '4+' ELSE CAST((y.f_icn + y.f_check_number + y.f_aim + y.f_attention + y.f_time_frame + y.f_wol + y.f_remark_desc + y.f_carrier_code_list + y.f_payment_status + y.f_payment_source + y.f_payment_code + y.f_insurance_type + y.f_insurance_name + y.f_charge_amount + y.f_dos + y.f_member_id + y.f_dob + y.f_group_number + y.f_patient_first_name + y.f_patient_last_name + y.f_reason_remark_by_cpt + y.f_reason_code + y.f_remark_codes_list) AS CHAR) END,
         y.gate_gap,
         y.icn_missing,
         y.ever_escalated,
         y.remark_present,
         y.payment_present
