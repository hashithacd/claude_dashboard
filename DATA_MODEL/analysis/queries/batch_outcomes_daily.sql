-- name:     batch_outcomes_daily
-- purpose:  What happens to visits in batches, especially AUTO batches: posted, still pending, or REJECTED, where a rejected visit
--           went afterwards, whether it was edited after the rejection, and the rejection comment.
-- params:   from_date & to_date (window on the transaction summary convertedDate), schema
-- source:   `{schema}`: ocr_mf_batch_transaction (row status) -> ocr_mf_batch_current_status (batch type / status)
--           -> ocr_mf_transaction_summary (dates, rejection_reason) -> visit_audit_history_log (edits, only joined for REJECTED rows)
-- rejected = batch row REJECTED, OR the transaction summary's own current_batch_status is REJECTED (ts_status). The comment
--           (rejection_reason) is only kept on summary rows that are CURRENTLY rejected; it is cleared once the visit is reposted, so
--           reposted visits show '(no comment)'. ts_status exposes the second case (batch row still PENDING_POSTING in a posted batch).
-- rules:    row_status = batch_transaction.pms_updated_status (PROCESSED / MANUALLY POSTED = posted, PENDING_POSTING, REJECTED, ...).
--           batch_type = batch_current_status.batch_type, 'STANDARD' when null/other (AUTO = automated batches).
--           fate (REJECTED rows only): 'posted in another batch' = the same transaction has a PROCESSED / MANUALLY POSTED row in a
--             different batch; 'in another batch, not posted'; 'no other batch'. Other rows: 'n/a'.
--           edited_after_reject (REJECTED rows only, 1/0): at least one visit_audit_history_log entry for the visit after the rejection time
--             (batch_transaction.last_modified_date); that log starts 2026-09-04 (visit_history_log stops 2026-09-04) and only its existence is tested. 0 = the visit was reposted with the information it had in the batch (inferred:
--             values are not read, only the existence of an edit). visit_number is a JOIN key only (guardrail JOIN_KEY_ONLY).
--           rejection_reason = transaction_summary.rejection_reason (free text, trimmed; '(no comment)' when empty).
-- client:   b.license_key (batch owner), the same key the AI / KPI datasets use. Transactions can carry another license key
--           (e.g. 162785 rows sit in 162661 batches), so bt.license_key must not be used.
-- grain:    additive counts (batch_rows); roll up in Parquet.
-- created:  2026-10-27
SELECT t.license_key, t.converted_date, t.deposit_date, t.batch_type, t.row_status, t.batch_status, t.ts_status, t.fate,
       t.edited_after_reject, t.rejection_reason, COUNT(*) AS batch_rows
FROM (
    SELECT bt.auto_id,
           b.license_key                                   AS license_key,
           CAST(ts.convertedDate AS DATE)                  AS converted_date,
           ts.deposit_date                                 AS deposit_date,
           CASE WHEN b.batch_type = 'AUTO' THEN 'AUTO' ELSE 'STANDARD' END AS batch_type,
           bt.pms_updated_status                           AS row_status,
           b.current_batch_status                          AS batch_status,
           COALESCE(ts.current_batch_status, '')           AS ts_status,
           CASE WHEN NOT (bt.pms_updated_status = 'REJECTED' OR ts.current_batch_status = 'REJECTED') THEN 'n/a'
                WHEN EXISTS (SELECT 1 FROM `{schema}`.`ocr_mf_batch_transaction` x
                             WHERE x.transaction_id = bt.transaction_id AND x.batch_id <> bt.batch_id
                               AND x.pms_updated_status IN ('PROCESSED', 'MANUALLY POSTED')) THEN 'posted in another batch'
                WHEN EXISTS (SELECT 1 FROM `{schema}`.`ocr_mf_batch_transaction` x
                             WHERE x.transaction_id = bt.transaction_id AND x.batch_id <> bt.batch_id) THEN 'in another batch, not posted'
                ELSE 'no other batch' END                  AS fate,
           CASE WHEN NOT (bt.pms_updated_status = 'REJECTED' OR ts.current_batch_status = 'REJECTED') THEN NULL
                WHEN COUNT(h.auto_id) > 0 THEN 1 ELSE 0 END AS edited_after_reject,
           CASE WHEN NOT (bt.pms_updated_status = 'REJECTED' OR ts.current_batch_status = 'REJECTED') THEN ''
                ELSE COALESCE(NULLIF(TRIM(ts.rejection_reason), ''), '(no comment)') END AS rejection_reason
    FROM `{schema}`.`ocr_mf_batch_transaction` bt
    JOIN `{schema}`.`ocr_mf_batch_current_status` b ON b.batch_id = bt.batch_id
    JOIN `{schema}`.`ocr_mf_transaction_summary` ts ON ts.auto_id = bt.transaction_id
    LEFT JOIN `{schema}`.`visit_audit_history_log` h
           ON h.license_key = ts.license_key AND h.file_name = ts.file_name AND h.page_number = ts.page_number AND h.visit_number = ts.visit_number
          AND (bt.pms_updated_status = 'REJECTED' OR ts.current_batch_status = 'REJECTED') AND h.log_timestamp > bt.last_modified_date
    WHERE ts.convertedDate >= '{from_date}'
      AND ts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
      AND LOWER(ts.file_name) NOT LIKE '%test%'
    GROUP BY bt.auto_id, b.license_key, CAST(ts.convertedDate AS DATE), ts.deposit_date, 5, bt.pms_updated_status,
             b.current_batch_status, ts.current_batch_status, 9, 11
) t
GROUP BY t.license_key, t.converted_date, t.deposit_date, t.batch_type, t.row_status, t.batch_status, t.fate,
         t.ts_status, t.edited_after_reject, t.rejection_reason
