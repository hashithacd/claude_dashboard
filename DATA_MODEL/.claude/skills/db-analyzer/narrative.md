# Database Documentation — SGH OCR Correspondence (HTRx)

> Generated with the `db-analyzer` skill (`.claude/skills/db-analyzer`). Metadata only — no row data was read. Analysis date: 2026-10-01.

## 1. Connection & Scope

| Item | Value |
|---|---|
| Engine | MySQL 8.0.42 (AWS RDS cluster `sgh-ml-common-prod`) |
| Endpoint used | **Reader instance** `sgh-ml-common-prod-instance-1-us-east-1b` (from `MYSQL_READER_HOST`), port 3306 |
| Account | `appuser-ocr-corr` (credentials in `config/env.prod`; never copied here) |
| Schemas analyzed | `sgh-ocr-correspondence-htrx` (main), `sgh-ocr-posting-management` |
| Other visible schemas (not in env, not analyzed) | `sgh-ocr-correspondence`, `sgh_paid_percentage` |
| Access mode | Session set to `READ ONLY`; `information_schema` queries only |

**Security note:** `config/env.prod` holds a DB password and `CLIENT_SECRET` in plain text inside a git repository. Add it to `.gitignore`, rotate the credentials if it was ever committed, and prefer a secrets manager.

## 2. Executive Summary

- **75 objects**: 61 base tables + 14 views (73 in `htrx`, 2 in `posting-management`).
- **Only 4 declared foreign keys** (RBAC area + `page_visits → pdf_pages`). Everything else relates through **implicit natural keys** (`license_key`, `file_name`, `page_number`, `visit_number`, `batch_id`, `page_range`). Integrity is enforced by the application, not the database.
- **Multi-tenant**: nearly every table carries `license_key` (tenant/practice id). It leads most composite keys and indexes and should be in every query predicate.
- **Data is concentrated** in a few tables (~11 GB): `ocr_mf_pdf_pages` (3.3M rows, 7.8 GB), `ocr_mf_page_visits` (2.9M), `visit_history_log` (2.0M), `ocr_mf_transaction_summary` (619K), `ocr_mf_batch_transaction` (294K), `multiple_page_ocr_data_cache` (80K, large OCR text).
- **A reporting layer already exists** as 14 views (portal usage, conversion, assignment, posting counts).

## 3. Business Domain Model

The system ingests EOB / payer correspondence PDFs, OCRs them page by page, extracts visits (patient claims), lets staff validate / assign / escalate them, then batches transactions for posting to a practice-management system (PMS / RCMA).

```
file level            page level (3.3M)        visit level (2.9M)         batch & posting
eob_conversion_  ->   ocr_mf_pdf_details  ->   ocr_mf_pdf_pages    ->    ocr_mf_page_visits
tracking              (license_key,file_name)  (+ page_number)           (FK page_id)
                                                    |
                                                    +-> ocr_mf_transaction_summary --current_batch_id--> ocr_mf_batch_current_status
                                                    +-> ocr_mf_rejected_transaction_summary                 |-> ocr_mf_batch_details (history)
                                                                                                            |-> ocr_mf_batch_transaction
rcma_batch_details --rcma_batch_id--> ocr_posting_request_details, ocr_mf_posting_details
AUDIT: visit_history_log, visit_audit_history_log, icn_change_log, edit_reasoncode_activity_log
RBAC: ocr_mf_clients / roles / features -> ocr_mf_privileges ; ocr_mf_user_roles(_log)
```

### Functional groups

| Group | Tables |
|---|---|
| Ingestion / file level | `eob_conversion_tracking`, `ocr_mf_pdf_details`, `ocr_mf_files_export`, `box_remote_storage_config` |
| Page & OCR | `ocr_mf_pdf_pages`, `ocr_mf_pdf_pages_converted`, `multiple_page_ocr_data_cache`, `ocr_row_data`, `data_backup` |
| Visit / transaction | `ocr_mf_page_visits`, `ocr_mf_transaction_summary`, `ocr_mf_rejected_transaction_summary`, `ocr_mf_transaction_assignment`, `ocr_mf_transaction_escalation_batch_details`, `ocr_mf_escalation_mapping` |
| Batch & posting | `ocr_mf_batch_current_status`, `ocr_mf_batch_details`, `ocr_mf_batch_transaction`, `rcma_batch_details`, `ocr_mf_posting_details`, `ocr_posting_request_details` (in both schemas), `ocr_mf_posting_category` |
| Audit / logging | `visit_history_log`, `visit_audit_history_log`, `icn_change_log`, `edit_reasoncode_activity_log`, `user_action_log`, `system_event_logs`, `ocr_mf_user_roles_log` |
| Reference / config | `ocr_mf_carrier`, `ocr_mf_carrier_group_code_list`, `ocr_mf_coordinates`, `ocr_mf_keywords`, `ocr_mf_reason_code_description_master`, `ocr_mf_reason_code_mapping`, `ocr_mf_reason_description`, `remark_codes_details`, `ocr_mf_write_off_codes`, `ocr_mf_stamp_option_list`, `ocr_mf_onshore_carrier_codes`, `ocr_mf_llm_combination_success_stats`, `ocr_mf_address_match_count`, `ocr_automated_keywords` |
| Security / RBAC | `ocr_mf_clients`, `ocr_mf_roles`, `ocr_mf_features`, `ocr_mf_privileges`, `ocr_mf_user_roles`, `ocr_user_features` |
| Reporting | `daily_converted_summaries` (table) + 14 views |
| Appeals / AVT / search | `avt_request`, `avt_request_log`, `level1_appeals_tracker`, `ocr_keyword_search_request_table` |

## 4. Relationships

### 4.1 Declared foreign keys (enforced by MySQL)

| Child | Column | Parent | Parent column | On delete |
|---|---|---|---|---|
| `ocr_mf_page_visits` | `page_id` | `ocr_mf_pdf_pages` | `auto_id` | CASCADE |
| `ocr_mf_privileges` | `role_fid` | `ocr_mf_roles` | `role_id` | RESTRICT |
| `ocr_mf_privileges` | `feature_fid` | `ocr_mf_features` | `feature_id` | RESTRICT |
| `ocr_mf_privileges` | `client_fid` | `ocr_mf_clients` | `client_uid` | RESTRICT |

### 4.2 Logical (inferred) relationships — heuristic, verify before relying on them

The heuristic found 52 candidates (full per-table list in the reference below). Core join paths:

| # | Child → Parent | Join columns | Cardinality |
|---|---|---|---|
| 1 | `ocr_mf_pdf_pages` → `ocr_mf_pdf_details` | `license_key, file_name` | N:1 (unique key `uk_license_file_page` on pages) |
| 2 | `ocr_mf_pdf_details` → `eob_conversion_tracking` | `license_key, file_name` | N:1 |
| 3 | `ocr_mf_transaction_summary` → `ocr_mf_pdf_pages` | `license_key, file_name, page_number` | N:1 |
| 4 | `ocr_mf_rejected_transaction_summary` → `ocr_mf_pdf_pages` | `license_key, file_name, page_number` | N:1 |
| 5 | `visit_history_log`, `visit_audit_history_log` → page/visit | `license_key, file_name, page_number, visit_number` | N:1 (audit) |
| 6 | `ocr_mf_batch_transaction` → `ocr_mf_batch_current_status` | `batch_id` | N:1 |
| 7 | `ocr_mf_batch_details` → `ocr_mf_batch_current_status` | `batch_id` | N:1 (status history) |
| 8 | `ocr_mf_posting_details`, `ocr_posting_request_details` → `rcma_batch_details` | `rcma_batch_id` | N:1 |
| 9 | `ocr_mf_transaction_summary`, `ocr_mf_rejected_transaction_summary` → `ocr_mf_transaction_escalation_batch_details` | `escalation_batch_id` | N:1 |
| 10 | `ocr_mf_user_roles`, `ocr_mf_user_roles_log` → `ocr_mf_roles` | `role_id` | N:1 |
| 11 | `ocr_mf_transaction_assignment`, `ocr_mf_files_export`, `ocr_keyword_search_request_table` → `ocr_mf_pdf_details` | `license_key, file_name` | N:1 |
| 12 | `avt_request_log` → `avt_request` | `request_id` | N:1 |

**Caveats**
- `avt_request_log.request_id → ocr_keyword_search_request_table` is a name collision; the correct parent is `avt_request`.
- `data_backup` and `ocr_mf_pdf_pages_converted` appear as parents only because they share column sets; they are empty/legacy page copies.
- `license_key` is a tenant discriminator with no master table (`ocr_mf_clients.license_key_list` is a list, not a row key).
- `ocr_posting_request_details` exists in **both** schemas. The `htrx` copy has 0 rows; the live one (~41K rows, 5.3 GB of request/response objects) is in `sgh-ocr-posting-management`.
- `ocr_mf_transaction_summary.current_batch_id` ↔ `ocr_mf_batch_current_status.batch_id` is expected from naming and its index, but was not detected automatically; confirm with the application owners.

## 5. OLTP Findings for Real-Time Decision Making

### 5.1 Strengths
- Composite indexes lead with `license_key` on hot tables (`ocr_mf_pdf_pages`, `ocr_mf_transaction_summary`), matching the multi-tenant access pattern.
- Work-queue indexes exist for assignment, escalation, posting status and page-group status.
- Pre-built views and a summary table (`daily_converted_summaries`) reduce ad-hoc scans.

### 5.2 Risks & recommendations

| # | Finding | Impact | Recommendation |
|---|---|---|---|
| 1 | Only 4 FKs; integrity is app-enforced | Orphans possible (visits without pages, batch rows without status) | Run periodic orphan checks; add FKs where volume permits (start with `batch_id`, `rcma_batch_id`) |
| 2 | 10 base tables lack a primary key: `edit_reasoncode_activity_log`, `ocr_mf_carrier`, `ocr_mf_carrier_old`, `ocr_mf_coordinates`, `ocr_mf_keywords`, `ocr_mf_privileges`, `ocr_mf_reason_description`, `ocr_mf_transaction_summary_copy`, `ocr_mf_user_roles_log`, `level1_appeals_tracker-bu` | No row identity; replication / online-DDL issues | Add surrogate PKs; drop `_old`, `_copy`, `-bu` tables once confirmed unused |
| 3 | `ocr_mf_carrier` (~9K rows) has no index | Full scans on carrier lookups | Index `(license_key, carrier_code)` |
| 4 | `ocr_posting_request_details` has only its PK and is 5.3 GB | Slow lookups by batch/status; heavy buffer-pool use | Index `(license_key, ocr_batch_id)` and status; archive or compress old request/response objects |
| 5 | `ocr_mf_pdf_pages` is 7.8 GB with OCR text inline and 10 indexes | Wide rows evict hot data; write amplification | Move OCR text to a side table; review redundant indexes (e.g. `auto_id` is indexed twice: PRIMARY and `auto_id`) |
| 6 | `visit_history_log` (2M) and audit logs grow unbounded | Index and storage growth | Partition by `log_timestamp` or archive after N months |
| 7 | Mixed naming (`LicenseKey` vs `license_key`, camelCase in views, hyphenated `level1_appeals_tracker-bu`) | Case/quoting bugs | Standardise on `snake_case`; avoid hyphens |
| 8 | Reporting views run against OLTP tables | Heavy dashboards compete with transactions | Keep dashboards on the **reader** endpoint; pre-aggregate hot KPIs (extend the `daily_converted_summaries` pattern) |

### 5.3 Real-time query guidelines
1. Always put `license_key` first in predicates to use the composite indexes.
2. Use the reader endpoint for analytics and the writer for transactional work.
3. Filter on indexed work-queue columns (`posting_status`, `assignment_status`, `page_group_status`) and bounded date windows (`document_uploaded_date`, `deposit_date`).
4. Avoid `SELECT *` on `ocr_mf_pdf_pages`, `multiple_page_ocr_data_cache`, `ocr_posting_request_details` (large text/JSON columns).
5. Row counts here are estimates; use `COUNT(*)` with a tenant + date filter when precision matters.

## 6. Reporting Views

`assignment_analysis_date_after_0425`, `assignment_analysis_date_after_0425_escalations`, `assignment_status_by_converted_date_after_0425`, `conversion_by_converted_date_after_0425`, `conversion_by_deposit_date`, `info_by_subscriberID_and_dos`, `info_by_visit_number`, `last_30days_portal_usage`, `last_30days_portal_usage_by_users`, `last_3month_converted_data_after_0425`, `last_3months_validated_after_0425_reasoncode_analysis`, `posted_visit_counts_by_deposit_date`, `single_page_ocr_data`, `multiple_page_ocr_data`.

## 7. Refreshing this document

```bash
python .claude/skills/db-analyzer/scripts/analyze_db.py --env config/env.prod --out schema.json
python .claude/skills/db-analyzer/scripts/generate_docs.py schema.json docs/DATABASE.md --narrative .claude/skills/db-analyzer/narrative.md
```
Or ask Claude to run the `db-analyzer` skill.

