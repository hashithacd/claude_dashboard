-- name:     llm_reason_code_success_daily
-- purpose:  ONE source for all LLM reason-code success views (total, client, carrier, reason) at the finest grain:
--           client x converted date x deposit date x carrier code x ground-truth reason code (the two KPI dates; the dashboard's
--           global Date basis switch picks one). Coarser levels = etl.py --rollup.
-- params:   days=N  (or from_date & to_date, applied to the visit's converted date, like the KPI funnel)
-- source:   `sgh-ocr-correspondence-htrx`: ocr_mf_batch_current_status -> ocr_mf_batch_transaction
--           -> ocr_mf_transaction_summary -> ocr_mf_page_visits
-- definition (docs/ANALYSIS.md section 3c): posted visit = validated visit behind a transaction of a POSTED batch,
--   dates = transaction summary convertedDate / deposit_date (batch posted date is no longer a dimension). reason_code is the GROUND TRUTH. carrier_code = page_visits.carrier_code_list.
--   LLM success = reason_code <> '-' AND reason_code = llm_identified_reason_code (exact match; a multi-code truth such as 'CO234,CO16' is matched if the LLM code is ANY of its codes, FIND_IN_SET).
--   Failed = llm_no_code (LLM returned '-'/blank) + llm_different_code. Per reason code, success_rate = LLM recall.
-- join path: page_visits.current_batch_id is only populated from Aug 2026, so history (Jun-Aug) is reached through
--   the batch transactions instead: bt.transaction_id = ts.auto_id, then ts -> visit on (license_key, file_name,
--   page_number, visit_number). visit_number is used as a JOIN KEY ONLY (guardrail JOIN_KEY_ONLY); it is never
--   selected, filtered, grouped or returned.
-- counting rule (aligned with the KPI funnel, 2026-10-27): a visit is posted only if page_visits.current_batch_id is not
--   null/blank and equals the POSTED batch of its transaction (= kpi-funnel rule 'in batch / posted'). Visits with an empty
--   current_batch_id (all of Jun-Jul, most of Aug) are NOT counted, so figures are only meaningful from 2026-09-01.
-- grain:    additive counts -> roll up to carrier / client in Parquet; never average rates.
-- perf:     driven by ~300K batch transactions (batch + auto_id joins are keyed), visits found by the
--           (file_name, page_number, visit_number) index; no scan of the 2.9M-row visits table.
-- created:  2026-10-01, extended to the 3-month history 2026-10-02
SELECT
    b.license_key                                              AS license_key,
    CAST(ts.convertedDate AS DATE)                             AS converted_date,
    ts.deposit_date                                            AS deposit_date,
    v.carrier_code_list                                        AS carrier_code,
    v.reason_code                                              AS reason_code,
    COUNT(*)                                                   AS posted_visits,
    SUM(v.reason_code <> '-' AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0)       AS llm_success,
    SUM(COALESCE(v.llm_identified_reason_code, '-') IN ('-', ''))                    AS llm_no_code,
    SUM(COALESCE(v.llm_identified_reason_code, '-') NOT IN ('-', '')
        AND NOT (v.reason_code <> '-' AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0)) AS llm_different_code,
    SUM(v.default_record = 1)                                  AS llm_proposed_visits,
    SUM(v.default_record = 1 AND v.reason_code <> '-'
        AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0)      AS llm_proposed_success
FROM `{schema}`.`ocr_mf_batch_current_status` b
JOIN `{schema}`.`ocr_mf_batch_transaction` bt
  ON bt.batch_id = b.batch_id
JOIN `{schema}`.`ocr_mf_transaction_summary` ts
  ON ts.auto_id = bt.transaction_id
JOIN `{schema}`.`ocr_mf_page_visits` v
  ON v.file_name = ts.file_name
 AND v.page_number = ts.page_number
 AND v.visit_number = ts.visit_number
WHERE b.current_batch_status = 'POSTED'
  AND b.pms_posted_date >= '{from_date}'                       -- pruning only: a visit cannot be posted before it was converted
  AND ts.convertedDate >= '{from_date}'
  AND ts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
  AND v.is_validated = 1
  AND v.current_batch_id = CAST(bt.batch_id AS CHAR)
  AND LOWER(v.file_name) NOT LIKE '%test%'
GROUP BY b.license_key, CAST(ts.convertedDate AS DATE), ts.deposit_date, v.carrier_code_list, v.reason_code
ORDER BY b.license_key, converted_date DESC, posted_visits DESC;
