-- name:     textract_sample_pages
-- purpose:  Deterministic sample of PAGE identifiers (license_key, file_name, page_number) of validated visits, with presence flags,
--           used to fetch the split page PDFs from S3 and run AWS Textract on them (analysis/textract/).
-- params:   from_date & to_date (window on summary convertedDate), schema, mod (1 page in <mod> is sampled, by CRC32 of file name + page)
-- output:   identifiers and 0/1 presence flags only. No patient, member, ICN or other values (icn only as a presence test, guardrail).
-- s3 key:   <PROFILE>/<license_key>/ocr_splitted/<file_name>/page_<NNNNN>.pdf in the main bucket (backend services/s3_key_resolver.py single_page_key);
--           ocr_mf_pdf_pages.file_path holds the same path as s3://<license_key>/ocr_splitted/<file_name>/page_<NNNNN>.pdf.
-- created:  2026-11-09
SELECT omts.license_key, omts.file_name, omts.page_number,
       MAX(CASE WHEN omts.icn IS NULL OR omts.icn = '' OR omts.icn = 'null' THEN 1 ELSE 0 END) AS icn_missing,
       MAX(CASE WHEN omts.remark_codes_list IS NULL OR omts.remark_codes_list IN ('', 'null', '-') THEN 0 ELSE 1 END) AS remark_present,
       MAX(CASE WHEN omts.reason_code IS NULL OR omts.reason_code IN ('', 'null', '-') THEN 0 ELSE 1 END) AS reason_present,
       COUNT(*) AS visits
FROM `{schema}`.`ocr_mf_transaction_summary` AS omts
WHERE omts.license_key IS NOT NULL
  AND omts.is_validated = 1
  AND omts.convertedDate >= '{from_date}'
  AND omts.convertedDate <  DATE_ADD('{to_date}', INTERVAL 1 DAY)
  AND LOWER(omts.file_name) NOT LIKE '%test%'
  AND MOD(CRC32(CONCAT(omts.file_name, '-', omts.page_number)), {mod}) = 0
GROUP BY omts.license_key, omts.file_name, omts.page_number
