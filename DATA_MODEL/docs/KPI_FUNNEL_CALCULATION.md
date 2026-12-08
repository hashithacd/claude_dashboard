# KPI funnel: HTRX calculation steps

> Source: `.claude/skills/kpi-funnel/SKILL.md` (data-owner rules), `analysis/queries/*.sql`, `analysis/datasets.json`, `dashboard/app.py` (page "KPI funnel"). Date: 2026-10-19. Refresh: `python .claude/skills/data-analysis/scripts/etl.py --run-all`. HTRX only (schema `sgh-ocr-correspondence-htrx`); OTHER runs the same queries on `sgh-ocr-correspondence`.
> Certainty: read from saved queries and code; measured facts were checked on 2026-10-19. Items marked *inferred* are not verified.

## 1. Data sources (HTRX)
| Table | Used for | Dataset |
|---|---|---|
| `ocr_mf_pdf_details` | page count / status reference; must equal page rows (check only) | none |
| `ocr_mf_pdf_pages` | pages converted, converted date, join to visits | `daily_conversion_summary`, `kpi_visits_daily` |
| `ocr_mf_transaction_summary` | one row per validated visit (counted rows) | `kpi_visits_daily` |
| `ocr_mf_page_visits` | validation type, LLM confirmation, `current_batch_id`, `batch_type`, reason codes | `kpi_visits_daily`, `llm_reason_code_success_daily` |
| `ocr_mf_batch_current_status`, `ocr_mf_batch_transaction` | POSTED batches and their transactions | `llm_reason_code_success_daily` |

Common rules: test files excluded (`LOWER(file_name) NOT LIKE '%test%'`); read-only, aggregate-only; last 92 days on each dataset's date column; `visit_number` only as a JOIN key.

## 2. Datasets
**`daily_conversion_summary`** (client x converted day): `converted_page_count = COUNT(*)` of `ocr_mf_pdf_pages` rows with `convertedDate` in the window.

**`kpi_visits_daily`** (client x converted day x validation type x `llm_confirmed` x `posting_type`):
1. Take validated summary rows (`is_validated = 1`, `convertedDate` in the window).
2. `LEFT JOIN` pages on `(license_key, file_name, page_number)`, then page_visits on `page_id` and `visit_number` and `is_validated = 1`.
3. `validation_type` = page_visits value, or `UNKNOWN` when no row matches.
4. `llm_confirmed = 'Yes'` when `llm_validation_confirmation = 1` AND `llm_validated_visit = visit_number`, whatever the validation type (compared through a second join of the same visit row, so `visit_number` stays inside a `JOIN ... ON`), else `No`.
5. `posting_type`: `current_batch_id` null or blank -> `NOT IN BATCH`; else `batch_type = 'AUTO'` -> `AUTO`; else `MANUAL`.
6. `validated_visits = COUNT(*)`.

**`llm_reason_code_success_daily`** (client x posted day x carrier x reason code): POSTED batches (`pms_posted_date` in the window) -> batch transactions -> summary rows -> page_visits on `(file_name, page_number, visit_number)`; keep `is_validated = 1` and visits whose `current_batch_id` is empty or equal to that batch. `posted_visits = COUNT(*)`, `llm_success = reason_code <> '-' AND reason_code = llm_identified_reason_code`, `llm_no_code` = AI code is `-`, blank or NULL.

## 3. Dashboard filters
Sidebar Clients and Period apply to each dataset's date column (`converted_date`; `posted_date` for the CARC dataset). Batch-based KPIs additionally use only visits converted from **2026-09-01** (`BATCH_FIELDS_FROM`), because `page_visits.current_batch_id` is empty before (0% in Jun and Jul, 5% in Aug, 86% in Sep).

## 4. The six KPIs (sums over filtered rows; rates recomputed from sums)
| KPI | Formula |
|---|---|
| # pages sent to SGH | `SUM(converted_page_count)` |
| Visit validation % (LLM) | `SUM(validated_visits WHERE in batch AND llm_confirmed = Yes) / SUM(validated_visits WHERE in batch)`; `in batch` = `posting_type <> 'NOT IN BATCH'`. Secondary reading in the tooltip: LLM / (LLM + MANUAL not LLM), in batch. |
| % of CARCs suggested | `(SUM(posted_visits) - SUM(llm_no_code)) / SUM(posted_visits)` |
| % of CARCs > 90% accuracy | Sum `posted_visits`, `llm_success` per (carrier, reason code); `success = 100 * llm_success / posted_visits`; keep combinations with more than 20 posted visits; KPI = combinations with success > 90 / kept combinations |
| Auto posted / total posted | `SUM(validated_visits WHERE posting_type = 'AUTO' AND batch_status = 'POSTED') / SUM(validated_visits WHERE in batch AND batch_status = 'POSTED')` (updated 2026-10-20; PENDING_APPROVAL is not posted) |
| Manually posted / total posted | same denominator, `posting_type = 'MANUAL'` and `batch_status = 'POSTED'` |
| Auto pending approval (visibility card) | `SUM(validated_visits WHERE posting_type = 'AUTO' AND batch_status = 'PENDING_APPROVAL')`; also a bar in the stage chart |

## 5. Current values (default period = all loaded data, converted from 2026-09-01 for batch KPIs)
| KPI | HTRX | OTHER |
|---|---|---|
| # pages sent to SGH | 1,191,039 | 18,051 |
| Visit validation % (LLM) | 75.2% | 59.5% |
| % of CARCs suggested | 77.7% | 63.0% |
| % of CARCs > 90% accuracy | 19.7% | 12.2% |
| Auto posted / total posted | 5.6% | 5.6% |
| Manually posted / total posted | 94.4% | 94.4% |

Superseded on 2026-10-20: after excluding PENDING_APPROVAL, auto / manual posted is 4.0% / 96.0% (HTRX, 776 auto visits pending approval) and 5.3% / 94.7% (OTHER, 6 pending). The table above shows the earlier values (5.6% = all AUTO visits in a batch). `kpi_visits_daily` gained key `batch_status` (join `ocr_mf_batch_current_status` on `batch_id = current_batch_id`, *inferred* link).

## 6. Checks and open points
- Page-count reconciliation SQL and the full list of measured facts and the audit of other statistics: see the skill (`.claude/skills/kpi-funnel/SKILL.md`, sections 4 to 6).
- % of CARCs suggested and > 90% still use posted batches and keep visits with an empty `current_batch_id`; this differs from the strict rule (open decision in the skill).
- "Accuracy" has no per-prediction confidence in the data, so it is measured per carrier x reason-code combination (*inferred* reading of the KPI).
