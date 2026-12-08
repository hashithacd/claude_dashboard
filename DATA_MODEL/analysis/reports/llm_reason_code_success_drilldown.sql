-- ============================================================================================
-- REPORT : LLM reason-code success  ->  ALL CLIENTS / CLIENT / CARRIER CODE / TRUE REASON CODE  (posted visits)
-- RUN    : paste into any MySQL client on the READ-ONLY reader endpoint. SELECT only. One pass over the data
--          (GROUP BY ... WITH ROLLUP produces every level at once).
-- READ   : per client: the CLIENT row first, then each CARRIER (largest first) with its REASON codes under it.
--          The ALL CLIENTS row is last. Filter on level_name to see just one level.
-- CHANGE : converted-date window (the KPI date; to use the deposit date change ts.convertedDate to ts.deposit_date) (default: last 92 days = the dashboard's 3 months) and the minimum-volume filter
--          (`posted_visits > 20` at the bottom: the standing display rule, because rates on tiny samples mislead;
--          set it to `>= 0` to see every combination).
-- RULES  : posted visit  = validated visit (is_validated=1) behind a transaction of a batch with status 'POSTED'
--                          (batch -> batch transaction -> transaction summary -> visit). A visit counts in the batch of
--                          its transaction only if its current_batch_id is empty or that same batch (no double counting).
--          ground truth  = the visit's final reason_code;  carrier code = ocr_mf_page_visits.carrier_code_list
--          LLM success   = reason_code (not '-') equals llm_identified_reason_code; a multi-code truth (e.g. CO234,CO16) counts as success if the
--                          LLM code is any one of its codes (full credit). Order of codes in the truth is irrelevant
--          LLM failed    = anything else (failed_no_code: LLM gave '-'/blank; failed_different_code: wrong code)
--          At REASON level, success_rate_pct = how often the LLM gets that true reason code right (recall).
--          *_proposed_* = only visits the LLM proposed (default_record=1). Test files excluded.
--          Rates are computed from summed counts. Same numbers as the Parquet dataset llm_reason_code_success_daily.
-- NOTE   : visit_number is used as a JOIN KEY ONLY (never selected or filtered). The result is aggregate-only.
-- SOURCE : `sgh-ocr-correspondence-htrx`: ocr_mf_batch_current_status, ocr_mf_batch_transaction,
--          ocr_mf_transaction_summary, ocr_mf_page_visits
-- ============================================================================================
WITH r AS (
    SELECT
        b.license_key                                       AS license_key,
        v.carrier_code_list                                 AS carrier_code,
        v.reason_code                                       AS reason_code,
        GROUPING(b.license_key)                             AS g_client,
        GROUPING(v.carrier_code_list)                       AS g_carrier,
        GROUPING(v.reason_code)                             AS g_reason,
        COUNT(*)                                            AS posted_visits,
        SUM(v.reason_code <> '-' AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0)       AS llm_success,
        SUM(COALESCE(v.llm_identified_reason_code, '-') IN ('-', ''))                    AS failed_no_code,
        SUM(COALESCE(v.llm_identified_reason_code, '-') NOT IN ('-', '')
            AND NOT (v.reason_code <> '-' AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0)) AS failed_different_code,
        SUM(v.default_record = 1)                           AS llm_proposed_visits,
        SUM(v.default_record = 1 AND v.reason_code <> '-'
            AND FIND_IN_SET(v.llm_identified_reason_code, v.reason_code) > 0) AS llm_proposed_success
    FROM `sgh-ocr-correspondence-htrx`.`ocr_mf_batch_current_status` b
    JOIN `sgh-ocr-correspondence-htrx`.`ocr_mf_batch_transaction` bt
      ON bt.batch_id = b.batch_id
    JOIN `sgh-ocr-correspondence-htrx`.`ocr_mf_transaction_summary` ts
      ON ts.auto_id = bt.transaction_id
    JOIN `sgh-ocr-correspondence-htrx`.`ocr_mf_page_visits` v
      ON v.file_name = ts.file_name
     AND v.page_number = ts.page_number
     AND v.visit_number = ts.visit_number
    WHERE b.current_batch_status = 'POSTED'
      AND ts.convertedDate >= DATE_SUB(CURDATE(), INTERVAL 91 DAY)    -- <- change window start
      AND ts.convertedDate <  DATE_ADD(CURDATE(), INTERVAL 1 DAY)     -- <- change window end
      AND v.is_validated = 1
      AND v.current_batch_id = CAST(bt.batch_id AS CHAR)
      AND LOWER(v.file_name) NOT LIKE '%test%'
    GROUP BY b.license_key, v.carrier_code_list, v.reason_code WITH ROLLUP
),
labelled AS (
    SELECT r.*,
           CASE WHEN g_client = 1 THEN 'ALL CLIENTS'
                WHEN g_carrier = 1 THEN 'CLIENT'
                WHEN g_reason = 1 THEN 'CARRIER'
                ELSE 'REASON' END AS level_name,
           SUM(CASE WHEN g_client = 0 AND g_carrier = 0 AND g_reason = 1 THEN posted_visits END)
               OVER (PARTITION BY license_key, carrier_code) AS carrier_total
    FROM r
)
SELECT
    IFNULL(license_key, 'ALL CLIENTS')                       AS client_license_key,
    level_name,
    carrier_code,
    reason_code                                              AS true_reason_code,
    posted_visits,
    llm_success,
    posted_visits - llm_success                              AS llm_failed,
    ROUND(100 * llm_success / posted_visits, 2)              AS success_rate_pct,
    failed_no_code,
    failed_different_code,
    llm_proposed_visits,
    ROUND(100 * llm_proposed_success / NULLIF(llm_proposed_visits, 0), 2) AS success_rate_proposed_pct
FROM labelled
WHERE posted_visits > 20                                     -- <- display rule: > 20 posted visits (>= 0 = show all)
ORDER BY (license_key IS NULL), license_key,
         IF(level_name = 'CLIENT', 2147483647, carrier_total) DESC,
         carrier_code, g_reason DESC, posted_visits DESC;
