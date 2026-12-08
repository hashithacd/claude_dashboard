---
name: kpi-funnel
description: Business rules and procedure for generating and checking the KPI funnel (pages sent, LLM visit validation %, CARCs suggested, CARCs > 90%, auto / manual posted) and any other visit, validation or posting statistic from the SGH OCR data. Use before adding or changing any KPI, dataset or dashboard view that counts pages, validated visits, LLM validation or posting.
---

# KPI funnel rules

Source of the rules: the data owner (given 2026-10-19). Rules are authoritative; the measured facts below were checked on HTRX (`sgh-ocr-correspondence-htrx`) on 2026-10-19. OTHER (`sgh-ocr-correspondence`) uses the same tables.

## 1. How the data is populated
1. `ocr_mf_pdf_details`: one row per uploaded file. `page_count`, `blank_page_count`, `status` (Completed / In Progress / Error), `display = 1`.
2. Upload, OCR, then page-level rows go to `ocr_mf_pdf_pages`.
3. `ocr_mf_page_visits`: visits the LLM identified, validated or not. `is_validated` = status, `validation_type` = `MANUAL` or `LLM_AUTOMATION`. A page with several visits has several rows (the page reference repeats).
4. On every validation the system updates `ocr_mf_transaction_summary`: one row per validated visit, plus one common row for the open (unreviewed) pages that are available for assignment.
5. Batching and PMS posting then run on the summary table.

## 2. Calculation rules
| Item | Rule |
|---|---|
| Page count | From `ocr_mf_pdf_details.page_count` or `COUNT(*)` of `ocr_mf_pdf_pages`; the two must always match (check in section 5). |
| Visit counts | Count validated rows of `ocr_mf_transaction_summary` (`is_validated = 1`; the open-pages row is not validated, so it drops out). |
| Visit attributes | Validation status / type, LLM confirmation, `current_batch_id` and `batch_type` are read from `ocr_mf_page_visits` (join: summary -> pages on `license_key, file_name, page_number` -> visits on `page_id` + `visit_number`, validated visit rows only). |
| Actually LLM validated | `llm_validation_confirmation = 1` AND `llm_validated_visit = visit_number`, whatever the `validation_type` (corrected by the data owner 2026-10-19; `validation_type` is NOT part of the condition). |
| LLM validation % | actually-LLM-validated visits / validated visits, **only over visits whose `current_batch_id` is not null**. (LLM / (LLM + MANUAL) is shown as a secondary reading.) |
| In batch / posted | `ocr_mf_page_visits.current_batch_id` not null (blank treated as null). |
| Auto vs manual posted | Among in-batch visits: `batch_type = 'AUTO'` is auto posted, everything else is manual posted. Denominator = all in-batch validated visits. |

Guardrails still apply: read-only, aggregate-only, `visit_number` only as a JOIN key (a comparison with another column goes inside a `JOIN ... ON`).

## 3. Implementation (do not duplicate)
- Query `analysis/queries/kpi_visits_daily.sql`, datasets `kpi_visits_daily` and `kpi_visits_daily_other` (grain: client x converted day x validation type x `llm_confirmed` x `posting_type` AUTO / MANUAL / NOT IN BATCH).
- Pages: `daily_conversion_summary` (`converted_page_count`). CARC KPIs: `llm_reason_code_success_daily`.
- Dashboard page "KPI funnel" in `dashboard/app.py`; step-by-step formulas in `docs/KPI_FUNNEL_CALCULATION.md`.
- New KPI: add a column or key to the `kpi_visits_daily` query, rebuild (delete the Parquet when the keys change, then `etl.py --run <dataset>`), read it in the page, run `python dashboard/smoke_test.py`, update the docs.

## 4. Measured facts and caveats (HTRX, 2026-10-19)
- **Page counts match**: for Completed files, `pdf_details.page_count` = rows in `pdf_pages` (3,050,199 pages, all 4,253 files equal). File names differ: `pdf_details.file_name` ends in `.pdf`, `pdf_pages.file_name` does not (join on `SUBSTRING(d.file_name, 1, CHAR_LENGTH(d.file_name) - 4)`). Excluding blanks (`page_count - blank_page_count`) matches for 4,246 of 4,253.
- **`page_visits.current_batch_id` coverage**: 0 for Jun and Jul 2026, 5% for Aug, 86% for Sep, 80% for Oct (validated visits by converted month). Batch-based KPIs are therefore only valid from `BATCH_FIELDS_FROM = 2026-09-01` (constant in `dashboard/app.py`); the dashboard clamps to it. The summary table's `current_batch_id` is populated much earlier (116K of 130K validated rows from 2026-07-17 vs 47K in `page_visits`).
- **`batch_type`** is NULL for most rows and `AUTO` for a few; `AUTO` also appears on rows without a `current_batch_id` (ignored, per rule).
- **LLM confirmation**: from 2026-09-01 every `LLM_AUTOMATION` visit meets the LLM condition, and so do 375 HTRX (3 OTHER) visits typed `MANUAL`; those are counted as LLM validated. Before September not checked.
- Auto posted is about 5.6% of in-batch visits (HTRX, Sep to Oct), far below the LLM validation share (about 75%): LLM validation is not the same as auto posting.

## 5. Checks to run when numbers look wrong
```sql
-- page counts: details vs pages (Completed files); expect files = equal_files
SELECT d.status, COUNT(*) AS files, SUM(d.page_count) AS details_pages, SUM(x.pg) AS page_rows, SUM(d.page_count = x.pg) AS equal_files
FROM `sgh-ocr-correspondence-htrx`.ocr_mf_pdf_details d
JOIN (SELECT license_key, file_name, COUNT(*) AS pg FROM `sgh-ocr-correspondence-htrx`.ocr_mf_pdf_pages
      WHERE LOWER(file_name) NOT LIKE '%test%' GROUP BY license_key, file_name) x
  ON x.license_key = d.license_key AND x.file_name = SUBSTRING(d.file_name, 1, CHAR_LENGTH(d.file_name) - 4)
WHERE d.file_name LIKE '%.pdf' AND d.display = 1 GROUP BY d.status;
```
Run it through `run_query.py --sql` (guarded). Also compare the dataset total (`kpi_visits_daily` sum) with the plain `COUNT(*)` of validated summary rows in the same window; they must be equal (a join that duplicates rows breaks this).

## 6. Audit: do the other statistics follow these rules? (2026-10-19)
| Statistic | Status | Difference |
|---|---|---|
| KPI funnel: pages, LLM validation %, auto / manual posted | Follows | Batch KPIs clamped to 2026-09-01. |
| KPI funnel: % CARCs suggested, % CARCs > 90% | Follows (2026-10-27) | `llm_reason_code_success_daily` now counts only visits with not-null `page_visits.current_batch_id` in POSTED batches (dashboard clamps to 2026-09-01). Dated by the two KPI dates (converted / deposit date, global dashboard switch), not the batch posted date. AI success = reason-code match (multi-code: any code). |
| AI reason code success page | Follows (2026-10-27) | Same dataset and rule as above. |
| Validated visits page | **Deviates** | "In batch / Not in batch" uses `ocr_mf_transaction_summary.current_batch_id`, not `page_visits.current_batch_id` (HTRX 115,380 vs 47,572 in batch); its validation-type split uses `validation_type`, not the LLM condition (375 HTRX visits differ). Visit counting (summary rows) and the join follow the rules. |
| Execution page | **Partly** | Pages from `pdf_pages` (matches `pdf_details` exactly, no automatic check on the page). "Validated visits" is `COUNT(DISTINCT page_visits.auto_id WHERE is_validated = 1)`, not summary rows, so it differs from the Validated visits page. |

Open decisions for the data owner: (1) switch the CARC KPIs and the AI reason code page to the strict not-null `current_batch_id` rule (loses Jun to Aug history), (2) switch the Validated visits page batch split to `page_visits.current_batch_id`, (3) count Execution "validated visits" from summary rows.
