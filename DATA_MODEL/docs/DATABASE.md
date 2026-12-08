# Database Documentation — SGH OCR Correspondence (HTRx)

> Generated with the `db-analyzer` skill (`.claude/skills/db-analyzer`). Metadata only — no row data was read. Analysis date: 2026-10-01. Refresh: `/refresh-db-docs`. Covers schema `sgh-ocr-correspondence-htrx`; the `sgh-ocr-correspondence` (OTHER clients) schema is not yet documented.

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

## Schema Reference (auto-generated)

_Row counts are InnoDB estimates from `information_schema` (not exact)._

### Schema `sgh-ocr-correspondence-htrx` — 73 objects

| Table | Type | Est. rows | Data | Index | PK | FKs (declared) |
|---|---|---:|---:|---:|---|---:|
| [`assignment_analysis_date_after_0425`](#sgh-ocr-correspondence-htrx-assignment-analysis-date-after-0425) | VIEW |  | 0 B | 0 B | — | 0 |
| [`assignment_analysis_date_after_0425_escalations`](#sgh-ocr-correspondence-htrx-assignment-analysis-date-after-0425-escalations) | VIEW |  | 0 B | 0 B | — | 0 |
| [`assignment_status_by_converted_date_after_0425`](#sgh-ocr-correspondence-htrx-assignment-status-by-converted-date-after-0425) | VIEW |  | 0 B | 0 B | — | 0 |
| [`avt_request`](#sgh-ocr-correspondence-htrx-avt-request) | table | 79 | 16.0 KB | 0 B | request_id | 0 |
| [`avt_request_log`](#sgh-ocr-correspondence-htrx-avt-request-log) | table | 79 | 16.0 KB | 0 B | auto_id | 0 |
| [`box_remote_storage_config`](#sgh-ocr-correspondence-htrx-box-remote-storage-config) | table | 0 | 16.0 KB | 16.0 KB | auto_id | 0 |
| [`conversion_by_converted_date_after_0425`](#sgh-ocr-correspondence-htrx-conversion-by-converted-date-after-0425) | VIEW |  | 0 B | 0 B | — | 0 |
| [`conversion_by_deposit_date`](#sgh-ocr-correspondence-htrx-conversion-by-deposit-date) | VIEW |  | 0 B | 0 B | — | 0 |
| [`daily_converted_summaries`](#sgh-ocr-correspondence-htrx-daily-converted-summaries) | table | 269 | 16.0 KB | 32.0 KB | license_key, conversion_date | 0 |
| [`data_backup`](#sgh-ocr-correspondence-htrx-data-backup) | table | 0 | 16.0 KB | 0 B | license_key, file_name, page_number | 0 |
| [`edit_reasoncode_activity_log`](#sgh-ocr-correspondence-htrx-edit-reasoncode-activity-log) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`eob_conversion_tracking`](#sgh-ocr-correspondence-htrx-eob-conversion-tracking) | table | 4,161 | 1.5 MB | 1.8 MB | license_key, file_name | 0 |
| [`icn_change_log`](#sgh-ocr-correspondence-htrx-icn-change-log) | table | 0 | 16.0 KB | 0 B | auto_id | 0 |
| [`info_by_subscriberID_and_dos`](#sgh-ocr-correspondence-htrx-info-by-subscriberid-and-dos) | VIEW |  | 0 B | 0 B | — | 0 |
| [`info_by_visit_number`](#sgh-ocr-correspondence-htrx-info-by-visit-number) | VIEW |  | 0 B | 0 B | — | 0 |
| [`last_30days_portal_usage`](#sgh-ocr-correspondence-htrx-last-30days-portal-usage) | VIEW |  | 0 B | 0 B | — | 0 |
| [`last_30days_portal_usage_by_users`](#sgh-ocr-correspondence-htrx-last-30days-portal-usage-by-users) | VIEW |  | 0 B | 0 B | — | 0 |
| [`last_3month_converted_data_after_0425`](#sgh-ocr-correspondence-htrx-last-3month-converted-data-after-0425) | VIEW |  | 0 B | 0 B | — | 0 |
| [`last_3months_validated_after_0425_reasoncode_analysis`](#sgh-ocr-correspondence-htrx-last-3months-validated-after-0425-reasoncode-analysis) | VIEW |  | 0 B | 0 B | — | 0 |
| [`level1_appeals_tracker`](#sgh-ocr-correspondence-htrx-level1-appeals-tracker) | table | 0 | 16.0 KB | 0 B | tracker_address_uid | 0 |
| [`level1_appeals_tracker-bu`](#sgh-ocr-correspondence-htrx-level1-appeals-tracker-bu) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`multiple_page_ocr_data_cache`](#sgh-ocr-correspondence-htrx-multiple-page-ocr-data-cache) | table | 79,665 | 675.7 MB | 15.6 MB | id | 0 |
| [`ocr_automated_keywords`](#sgh-ocr-correspondence-htrx-ocr-automated-keywords) | table | 0 | 16.0 KB | 0 B | keyword_id | 0 |
| [`ocr_keyword_search_request_table`](#sgh-ocr-correspondence-htrx-ocr-keyword-search-request-table) | table | 293 | 80.0 KB | 0 B | request_id | 0 |
| [`ocr_mf_address_match_count`](#sgh-ocr-correspondence-htrx-ocr-mf-address-match-count) | table | 0 | 16.0 KB | 0 B | week_id | 0 |
| [`ocr_mf_batch_current_status`](#sgh-ocr-correspondence-htrx-ocr-mf-batch-current-status) | table | 5,289 | 1.5 MB | 0 B | batch_id | 0 |
| [`ocr_mf_batch_details`](#sgh-ocr-correspondence-htrx-ocr-mf-batch-details) | table | 20,868 | 2.5 MB | 0 B | auto_id | 0 |
| [`ocr_mf_batch_transaction`](#sgh-ocr-correspondence-htrx-ocr-mf-batch-transaction) | table | 293,606 | 72.7 MB | 16.0 MB | license_key, batch_id, transaction_id | 0 |
| [`ocr_mf_carrier`](#sgh-ocr-correspondence-htrx-ocr-mf-carrier) | table | 8,972 | 1.5 MB | 0 B | — | 0 |
| [`ocr_mf_carrier_group_code_list`](#sgh-ocr-correspondence-htrx-ocr-mf-carrier-group-code-list) | table | 0 | 16.0 KB | 0 B | id | 0 |
| [`ocr_mf_carrier_old`](#sgh-ocr-correspondence-htrx-ocr-mf-carrier-old) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`ocr_mf_clients`](#sgh-ocr-correspondence-htrx-ocr-mf-clients) | table | 0 | 16.0 KB | 0 B | client_uid | 0 |
| [`ocr_mf_coordinates`](#sgh-ocr-correspondence-htrx-ocr-mf-coordinates) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`ocr_mf_escalation_mapping`](#sgh-ocr-correspondence-htrx-ocr-mf-escalation-mapping) | table | 54 | 16.0 KB | 16.0 KB | auto_id | 0 |
| [`ocr_mf_features`](#sgh-ocr-correspondence-htrx-ocr-mf-features) | table | 0 | 16.0 KB | 0 B | feature_id | 0 |
| [`ocr_mf_files_export`](#sgh-ocr-correspondence-htrx-ocr-mf-files-export) | table | 3,787 | 1.5 MB | 0 B | export_id | 0 |
| [`ocr_mf_keywords`](#sgh-ocr-correspondence-htrx-ocr-mf-keywords) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`ocr_mf_llm_combination_success_stats`](#sgh-ocr-correspondence-htrx-ocr-mf-llm-combination-success-stats) | table | 76,076 | 6.5 MB | 9.5 MB | auto_id | 0 |
| [`ocr_mf_onshore_carrier_codes`](#sgh-ocr-correspondence-htrx-ocr-mf-onshore-carrier-codes) | table | 61 | 16.0 KB | 64.0 KB | auto_id | 0 |
| [`ocr_mf_page_visits`](#sgh-ocr-correspondence-htrx-ocr-mf-page-visits) | table | 2,936,615 | 1.4 GB | 460.0 MB | auto_id | 1 |
| [`ocr_mf_pdf_details`](#sgh-ocr-correspondence-htrx-ocr-mf-pdf-details) | table | 3,517 | 1.4 MB | 624.0 KB | license_key, file_name | 0 |
| [`ocr_mf_pdf_pages`](#sgh-ocr-correspondence-htrx-ocr-mf-pdf-pages) | table | 3,279,919 | 5.8 GB | 1.5 GB | auto_id | 0 |
| [`ocr_mf_pdf_pages_converted`](#sgh-ocr-correspondence-htrx-ocr-mf-pdf-pages-converted) | table | 0 | 16.0 KB | 0 B | license_key, file_name, page_number | 0 |
| [`ocr_mf_posting_category`](#sgh-ocr-correspondence-htrx-ocr-mf-posting-category) | table | 0 | 16.0 KB | 0 B | auto_id | 0 |
| [`ocr_mf_posting_details`](#sgh-ocr-correspondence-htrx-ocr-mf-posting-details) | table | 0 | 16.0 KB | 16.0 KB | posting_id | 0 |
| [`ocr_mf_privileges`](#sgh-ocr-correspondence-htrx-ocr-mf-privileges) | table | 0 | 16.0 KB | 48.0 KB | — | 3 |
| [`ocr_mf_reason_code_description_master`](#sgh-ocr-correspondence-htrx-ocr-mf-reason-code-description-master) | table | 394 | 96.0 KB | 16.0 KB | auto_id | 0 |
| [`ocr_mf_reason_code_mapping`](#sgh-ocr-correspondence-htrx-ocr-mf-reason-code-mapping) | table | 168 | 48.0 KB | 0 B | id | 0 |
| [`ocr_mf_reason_description`](#sgh-ocr-correspondence-htrx-ocr-mf-reason-description) | table | 399 | 112.0 KB | 0 B | — | 0 |
| [`ocr_mf_rejected_transaction_summary`](#sgh-ocr-correspondence-htrx-ocr-mf-rejected-transaction-summary) | table | 7,387 | 31.7 MB | 4.5 MB | license_key, file_name, page_range, visit_number, page_number, page_group_start | 0 |
| [`ocr_mf_roles`](#sgh-ocr-correspondence-htrx-ocr-mf-roles) | table | 0 | 16.0 KB | 0 B | role_id | 0 |
| [`ocr_mf_stamp_option_list`](#sgh-ocr-correspondence-htrx-ocr-mf-stamp-option-list) | table | 6 | 16.0 KB | 0 B | id | 0 |
| [`ocr_mf_transaction_assignment`](#sgh-ocr-correspondence-htrx-ocr-mf-transaction-assignment) | table | 0 | 16.0 KB | 0 B | assignment_auto_id | 0 |
| [`ocr_mf_transaction_escalation_batch_details`](#sgh-ocr-correspondence-htrx-ocr-mf-transaction-escalation-batch-details) | table | 0 | 16.0 KB | 16.0 KB | escalation_batch_id | 0 |
| [`ocr_mf_transaction_summary`](#sgh-ocr-correspondence-htrx-ocr-mf-transaction-summary) | table | 618,609 | 1.1 GB | 372.3 MB | license_key, file_name, page_range, visit_number, page_number, page_group_start | 0 |
| [`ocr_mf_transaction_summary_copy`](#sgh-ocr-correspondence-htrx-ocr-mf-transaction-summary-copy) | table | 0 | 16.0 KB | 0 B | — | 0 |
| [`ocr_mf_transaction_zip_export_log`](#sgh-ocr-correspondence-htrx-ocr-mf-transaction-zip-export-log) | table | 0 | 16.0 KB | 16.0 KB | export_id | 0 |
| [`ocr_mf_user_roles`](#sgh-ocr-correspondence-htrx-ocr-mf-user-roles) | table | 0 | 16.0 KB | 32.0 KB | user_name, application, license_key, role_id | 0 |
| [`ocr_mf_user_roles_log`](#sgh-ocr-correspondence-htrx-ocr-mf-user-roles-log) | table | 0 | 16.0 KB | 16.0 KB | — | 0 |
| [`ocr_mf_vCustomCollectionWorksheet`](#sgh-ocr-correspondence-htrx-ocr-mf-vcustomcollectionworksheet) | table | 0 | 16.0 KB | 0 B | LicenseKey, VisitFID | 0 |
| [`ocr_mf_write_off_codes`](#sgh-ocr-correspondence-htrx-ocr-mf-write-off-codes) | table | 258 | 48.0 KB | 48.0 KB | auto_id | 0 |
| [`ocr_posting_request_details`](#sgh-ocr-correspondence-htrx-ocr-posting-request-details) | table | 0 | 16.0 KB | 0 B | object_id | 0 |
| [`ocr_row_data`](#sgh-ocr-correspondence-htrx-ocr-row-data) | table | 0 | 16.0 KB | 0 B | license_key, page_start, document_name | 0 |
| [`ocr_user_features`](#sgh-ocr-correspondence-htrx-ocr-user-features) | table | 0 | 16.0 KB | 0 B | user | 0 |
| [`posted_visit_counts_by_deposit_date`](#sgh-ocr-correspondence-htrx-posted-visit-counts-by-deposit-date) | VIEW |  | 0 B | 0 B | — | 0 |
| [`rcma_batch_details`](#sgh-ocr-correspondence-htrx-rcma-batch-details) | table | 0 | 16.0 KB | 0 B | rcma_batch_id | 0 |
| [`remark_codes_details`](#sgh-ocr-correspondence-htrx-remark-codes-details) | table | 1,089 | 176.0 KB | 16.0 KB | auto_id | 0 |
| [`sample`](#sgh-ocr-correspondence-htrx-sample) | table | 0 | 16.0 KB | 0 B | id | 0 |
| [`single_page_ocr_data`](#sgh-ocr-correspondence-htrx-single-page-ocr-data) | VIEW |  | 0 B | 0 B | — | 0 |
| [`system_event_logs`](#sgh-ocr-correspondence-htrx-system-event-logs) | table | 39 | 16.0 KB | 16.0 KB | log_id | 0 |
| [`user_action_log`](#sgh-ocr-correspondence-htrx-user-action-log) | table | 0 | 16.0 KB | 0 B | auto_id | 0 |
| [`visit_audit_history_log`](#sgh-ocr-correspondence-htrx-visit-audit-history-log) | table | 58,270 | 116.6 MB | 14.6 MB | auto_id | 0 |
| [`visit_history_log`](#sgh-ocr-correspondence-htrx-visit-history-log) | table | 2,016,131 | 820.0 MB | 226.0 MB | auto_id | 0 |

### Schema `sgh-ocr-posting-management` — 2 objects

| Table | Type | Est. rows | Data | Index | PK | FKs (declared) |
|---|---|---:|---:|---:|---|---:|
| [`multiple_page_ocr_data`](#sgh-ocr-posting-management-multiple-page-ocr-data) | VIEW |  | 0 B | 0 B | — | 0 |
| [`ocr_posting_request_details`](#sgh-ocr-posting-management-ocr-posting-request-details) | table | 41,152 | 4.9 GB | 0 B | object_id | 0 |

## `sgh-ocr-correspondence-htrx` — table details

### sgh-ocr-correspondence-htrx assignment_analysis_date_after_0425

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `converted_date` | date | Y |  |  |  |
| 3 | `assigned_date` | date | Y |  |  |  |
| 4 | `assignment_status` | tinyint(1) | Y | 0 |  |  |
| 5 | `assignee` | varchar(45) | Y |  |  |  |
| 6 | `assigner` | varchar(45) | Y |  |  |  |
| 7 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 8 | `validation_mode` | varchar(45) | Y |  |  |  |
| 9 | `validation_type` | varchar(15) | Y |  |  |  |
| 10 | `reviewed_page` | int | Y |  |  |  |
| 11 | `visit_number` | varchar(45) | Y |  |  |  |
| 12 | `certainty` | float | Y |  |  |  |
| 13 | `expected_assign_date` | date | Y |  |  |  |
| 14 | `UID` | varchar(279) | N |  |  |  |
| 15 | `convertedDate_bucket` | varchar(5) | N |  |  |  |

### sgh-ocr-correspondence-htrx assignment_analysis_date_after_0425_escalations

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `converted_date` | date | Y |  |  |  |
| 3 | `assigned_date` | date | Y |  |  |  |
| 4 | `assignment_status` | tinyint(1) | Y | 0 |  |  |
| 5 | `assignee` | varchar(45) | Y |  |  |  |
| 6 | `assigner` | varchar(45) | Y |  |  |  |
| 7 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 8 | `validation_mode` | varchar(45) | Y |  |  |  |
| 9 | `validation_type` | varchar(15) | Y |  |  |  |
| 10 | `reviewed_page` | int | Y |  |  |  |
| 11 | `visit_number` | varchar(45) | Y |  |  |  |
| 12 | `escalation_category` | varchar(45) | Y |  |  |  |
| 13 | `page_group_start` | int | Y |  |  |  |
| 14 | `page_group_end` | int | Y |  |  |  |
| 15 | `display_file_name` | varchar(255) | Y |  |  |  |
| 16 | `expected_assign_date` | date | Y |  |  |  |
| 17 | `convertedDate_bucket` | varchar(5) | N |  |  |  |

### sgh-ocr-correspondence-htrx assignment_status_by_converted_date_after_0425

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `converted_date` | date | Y |  |  |  |
| 3 | `assignmentTrueCount` | decimal(23,0) | Y |  |  |  |
| 4 | `assignmentFalseCount` | decimal(23,0) | Y |  |  |  |
| 5 | `notAssignPercentage` | decimal(29,5) | Y |  |  |  |

### sgh-ocr-correspondence-htrx avt_request

_BASE TABLE · InnoDB · ~79 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(255) | Y |  |  |  |
| 2 | `request_id` | int | N |  | PRI | auto_increment |
| 3 | `target_tracker_id` | int | Y |  |  |  |
| 4 | `requested_by` | varchar(255) | Y |  |  |  |
| 5 | `request_status` | varchar(45) | Y |  |  |  |
| 6 | `request_type` | varchar(45) | Y |  |  |  |
| 7 | `requested_date` | datetime | Y |  |  |  |
| 8 | `payer` | varchar(255) | Y |  |  |  |
| 9 | `address_line_1` | varchar(255) | Y |  |  |  |
| 10 | `address_line_2` | varchar(255) | Y |  |  |  |
| 11 | `zip` | varchar(255) | Y |  |  |  |
| 12 | `reviewed_by` | varchar(255) | Y |  |  |  |
| 13 | `reviewed_date` | datetime | Y |  |  |  |
| 14 | `plan_type` | varchar(255) | Y |  |  |  |
| 15 | `appeal_type` | varchar(255) | Y |  |  |  |
| 16 | `preferred_method_of_submission` | varchar(255) | Y |  |  |  |
| 17 | `tfl_for_appeal_dod` | varchar(255) | Y |  |  |  |
| 18 | `tfl_for_appeal_dos` | varchar(255) | Y |  |  |  |
| 19 | `cms_required` | varchar(255) | Y |  |  |  |
| 20 | `review_form` | varchar(255) | Y |  |  |  |
| 21 | `original_cms` | varchar(255) | Y |  |  |  |
| 22 | `eob_required` | varchar(255) | Y |  |  |  |
| 23 | `wol_form` | varchar(255) | Y |  |  |  |
| 24 | `fax` | varchar(255) | Y |  |  |  |
| 25 | `amd_payer_name` | varchar(255) | Y |  |  |  |
| 26 | `amd_carrier_code` | varchar(255) | Y |  |  |  |
| 27 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(request_id)

### sgh-ocr-correspondence-htrx avt_request_log

_BASE TABLE · InnoDB · ~79 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `request_id` | int | Y |  |  |  |
| 3 | `user` | varchar(255) | Y |  |  |  |
| 4 | `inserted_date` | datetime | Y |  |  |  |
| 5 | `status` | varchar(45) | Y |  |  |  |
| 6 | `change_field` | varchar(255) | Y |  |  |  |
| 7 | `request_type` | varchar(45) | Y |  |  |  |
| 8 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id)
- _Inferred (high)_ `request_id` → `avt_request`
- _Inferred (high)_ `request_id` → `ocr_keyword_search_request_table`

### sgh-ocr-correspondence-htrx box_remote_storage_config

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(255) | N |  | UNI |  |
| 3 | `app_name` | varchar(255) | N |  |  |  |
| 4 | `app_email` | varchar(255) | N |  |  |  |
| 5 | `box_input_folder_id` | varchar(255) | N |  |  |  |
| 6 | `box_output_folder_id` | varchar(255) | N |  |  |  |
| 7 | `is_enabled` | tinyint(1) | N |  |  |  |
| 8 | `last_synced_cursor` | text | Y |  |  |  |
| 9 | `created_at` | datetime | N |  |  |  |
| 10 | `updated_at` | datetime | N |  |  |  |
| 11 | `client_id` | varchar(255) | N |  |  |  |
| 12 | `client_secret` | varchar(255) | N |  |  |  |
| 13 | `jwt_key_id` | varchar(255) | N |  |  |  |
| 14 | `private_key` | text | N |  |  |  |
| 15 | `private_key_passphrase` | varchar(255) | N |  |  |  |
| 16 | `enterprise_id` | varchar(255) | N |  |  |  |

**Indexes:** `license_key` (unique)(license_key); `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx conversion_by_converted_date_after_0425

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `converted_date` | date | Y |  |  |  |
| 3 | `fileCount` | bigint | N | 0 |  |  |
| 4 | `pagesCount` | bigint | N | 0 |  |  |
| 5 | `blankPagesCount` | decimal(25,0) | Y |  |  |  |
| 6 | `reviewed_page` | decimal(25,0) | Y |  |  |  |
| 7 | `validatedCount` | decimal(25,0) | Y |  |  |  |

### sgh-ocr-correspondence-htrx conversion_by_deposit_date

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `deposit_date` | date | Y |  |  |  |
| 3 | `fileCount` | bigint | N | 0 |  |  |
| 4 | `pagesCount` | bigint | N | 0 |  |  |
| 5 | `blankPagesCount` | decimal(25,0) | Y |  |  |  |
| 6 | `reviewed_page` | decimal(25,0) | Y |  |  |  |
| 7 | `patient_not_in_AMD` | bigint | N | 0 |  |  |
| 8 | `escalation_count` | bigint | N | 0 |  |  |
| 9 | `escalated_page_count` | decimal(32,0) | N | 0 |  |  |

### sgh-ocr-correspondence-htrx daily_converted_summaries

_BASE TABLE · InnoDB · ~269 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  | PRI |  |
| 2 | `conversion_date` | date | N |  | PRI |  |
| 3 | `file_count` | int | Y | 0 |  |  |
| 4 | `pages_count` | int | Y | 0 |  |  |
| 5 | `blank_pages_count` | int | Y | 0 |  |  |
| 6 | `validated_count` | int | Y | 0 |  |  |
| 7 | `blank_pages_percentage` | decimal(5,2) | Y | 0.00 |  |  |
| 8 | `created_at` | timestamp | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 9 | `updated_at` | timestamp | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |
| 10 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `idx_conversion_date_desc`(conversion_date, license_key); `idx_license_key`(license_key); `PRIMARY` (unique)(license_key, conversion_date)

### sgh-ocr-correspondence-htrx data_backup

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | int | N |  | PRI |  |
| 2 | `file_name` | varchar(255) | N |  | PRI |  |
| 3 | `page_number` | varchar(255) | N |  | PRI |  |
| 4 | `ocr_string` | mediumtext | Y |  |  |  |
| 5 | `convertedDate` | datetime | Y |  |  |  |
| 6 | `payer_name_uid` | varchar(255) | Y |  |  |  |
| 7 | `page_size` | varchar(255) | Y |  |  |  |
| 8 | `file_path` | varchar(255) | Y |  |  |  |
| 9 | `payer_tag` | varchar(255) | Y | - |  |  |
| 10 | `mailing_address` | varchar(45) | Y | - |  |  |
| 11 | `keyword_found` | tinyint(1) | Y | 0 |  |  |
| 12 | `visit_number` | varchar(45) | Y | - |  |  |
| 13 | `member_id` | varchar(45) | Y | - |  |  |
| 14 | `dos` | varchar(45) | Y | - |  |  |
| 15 | `carrier_code_list` | varchar(255) | Y | - |  |  |
| 16 | `patient_first_name` | varchar(45) | Y | - |  |  |
| 17 | `patient_middle_name` | varchar(45) | Y | - |  |  |
| 18 | `patient_last_name` | varchar(45) | Y | - |  |  |
| 19 | `insurance_name` | varchar(45) | Y | - |  |  |
| 20 | `group_number` | varchar(45) | Y | - |  |  |
| 21 | `charge_amount` | float | Y |  |  |  |
| 22 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 23 | `validation_type` | char(15) | Y | NOT VALIDATED |  |  |
| 24 | `validated_date` | date | Y | 0000-00-00 |  |  |
| 25 | `keyword_found_text` | mediumtext | Y |  |  |  |
| 26 | `dob` | date | Y |  |  |  |
| 27 | `tracker_address` | varchar(255) | Y | - |  |  |
| 28 | `do_addresses_match` | varchar(255) | Y | - |  |  |
| 29 | `written_back` | varchar(255) | Y | - |  |  |
| 30 | `written_back_date` | date | Y |  |  |  |
| 31 | `identified_zip_code` | varchar(255) | Y |  |  |  |
| 32 | `correspondence_address` | varchar(255) | Y | - |  |  |
| 33 | `identified_po_box` | varchar(255) | Y | - |  |  |
| 34 | `page_range` | varchar(45) | Y | - |  |  |
| 35 | `reason_code` | varchar(45) | Y | - |  |  |
| 36 | `posting_status` | varchar(45) | Y | pending |  |  |
| 37 | `posted_address` | varchar(45) | Y | - |  |  |
| 38 | `posted_date` | varchar(45) | Y |  |  |  |
| 39 | `verified_by` | varchar(45) | Y | - |  |  |
| 40 | `key_word_list` | mediumtext | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(license_key, file_name, page_number)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`

### sgh-ocr-correspondence-htrx edit_reasoncode_activity_log

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `Edited_by` | varchar(255) | Y |  |  |  |
| 2 | `Edited_time` | datetime | Y |  |  |  |
| 3 | `reason_code` | varchar(50) | Y |  |  |  |
| 4 | `edit_reason` | mediumtext | Y |  |  |  |
| 5 | `page_number` | int | Y |  |  |  |
| 6 | `visit_id` | varchar(50) | Y |  |  |  |
| 7 | `license_key` | varchar(50) | Y |  |  |  |
| 8 | `file_name` | varchar(255) | Y |  |  |  |
| 9 | `display` | tinyint(1) | N | 1 |  |  |
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`

### sgh-ocr-correspondence-htrx eob_conversion_tracking

_BASE TABLE · InnoDB · ~4,161 rows · Tracks EOB uploads and ERA conversion status_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `license_key` | int | N |  | PRI |  |
| 3 | `file_name` | varchar(255) | N |  | PRI |  |
| 4 | `file_size` | int | N |  |  |  |
| 5 | `uploaded_date` | datetime | N | CURRENT_TIMESTAMP | MUL | DEFAULT_GENERATED |
| 6 | `uploaded_by` | varchar(255) | N |  | MUL |  |
| 7 | `status` | enum('PENDING','IN_PROGRESS','COMPLETED','ERROR') | N | PENDING | MUL |  |
| 8 | `transfer_status` | enum('TRANSFERRED','NOT_TRANSFERRED') | N | NOT_TRANSFERRED |  |  |
| 9 | `error_message` | text | Y |  |  |  |
| 10 | `updated_at` | datetime | N | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |
| 11 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `auto_id` (unique)(auto_id); `idx_auto_id`(auto_id); `idx_license_key`(license_key); `idx_status`(status); `idx_uploaded_by`(uploaded_by); `idx_uploaded_date`(uploaded_date); `PRIMARY` (unique)(license_key, file_name)

### sgh-ocr-correspondence-htrx icn_change_log

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(45) | Y |  |  |  |
| 3 | `document_name` | varchar(255) | Y |  |  |  |
| 4 | `page_number` | varchar(255) | Y |  |  |  |
| 5 | `visit_number` | varchar(255) | Y |  |  |  |
| 6 | `icn_number` | varchar(255) | Y |  |  |  |
| 7 | `updated_by` | varchar(255) | Y |  |  |  |
| 8 | `updated_date` | datetime | Y |  |  |  |
| 9 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx info_by_subscriberID_and_dos

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(100) | N |  |  |  |
| 2 | `page_start` | int | N |  |  |  |
| 3 | `document_name` | varchar(100) | N |  |  |  |
| 4 | `document_uid` | varchar(100) | Y |  |  |  |
| 5 | `page_end` | int | Y |  |  |  |
| 6 | `total_page_size` | varchar(45) | Y |  |  |  |
| 7 | `visit_number` | varchar(100) | Y |  |  |  |
| 8 | `insurance_name` | varchar(100) | Y |  |  |  |
| 9 | `carrier_code` | varchar(45) | Y |  |  |  |
| 10 | `check_number` | varchar(100) | Y |  |  |  |
| 11 | `icn` | varchar(100) | Y |  |  |  |
| 12 | `subscriber_id` | varchar(100) | Y |  |  |  |
| 13 | `group_number` | varchar(100) | Y |  |  |  |
| 14 | `Patient_Name` | varchar(100) | Y |  |  |  |
| 15 | `Patient_DOB` | date | Y |  |  |  |
| 16 | `TotalCharges` | varchar(100) | Y |  |  |  |
| 17 | `DOS` | date | Y |  |  |  |
| 18 | `First_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 19 | `First_Billed_Name` | varchar(100) | Y |  |  |  |
| 20 | `First_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 21 | `Last_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 22 | `Last_Billed_Name` | varchar(100) | Y |  |  |  |
| 23 | `Last_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 24 | `reason_code` | varchar(45) | Y |  |  |  |
| 25 | `remark_code` | varchar(45) | Y |  |  |  |
| 26 | `denial_description` | varchar(250) | Y |  |  |  |
| 27 | `page_location` | varchar(200) | Y |  |  |  |
| 28 | `pdf_location` | varchar(100) | Y |  |  |  |
| 29 | `inserted_date` | datetime | Y |  |  |  |
| 30 | `updated_date` | datetime | Y |  |  |  |

### sgh-ocr-correspondence-htrx info_by_visit_number

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(100) | N |  |  |  |
| 2 | `page_start` | int | N |  |  |  |
| 3 | `document_name` | varchar(100) | N |  |  |  |
| 4 | `document_uid` | varchar(100) | Y |  |  |  |
| 5 | `page_end` | int | Y |  |  |  |
| 6 | `total_page_size` | varchar(45) | Y |  |  |  |
| 7 | `visit_number` | varchar(100) | Y |  |  |  |
| 8 | `insurance_name` | varchar(100) | Y |  |  |  |
| 9 | `carrier_code` | varchar(45) | Y |  |  |  |
| 10 | `check_number` | varchar(100) | Y |  |  |  |
| 11 | `icn` | varchar(100) | Y |  |  |  |
| 12 | `subscriber_id` | varchar(100) | Y |  |  |  |
| 13 | `group_number` | varchar(100) | Y |  |  |  |
| 14 | `Patient_Name` | varchar(100) | Y |  |  |  |
| 15 | `Patient_DOB` | date | Y |  |  |  |
| 16 | `TotalCharges` | varchar(100) | Y |  |  |  |
| 17 | `DOS` | date | Y |  |  |  |
| 18 | `First_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 19 | `First_Billed_Name` | varchar(100) | Y |  |  |  |
| 20 | `First_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 21 | `Last_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 22 | `Last_Billed_Name` | varchar(100) | Y |  |  |  |
| 23 | `Last_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 24 | `reason_code` | varchar(45) | Y |  |  |  |
| 25 | `remark_code` | varchar(45) | Y |  |  |  |
| 26 | `denial_description` | varchar(250) | Y |  |  |  |
| 27 | `page_location` | varchar(200) | Y |  |  |  |
| 28 | `pdf_location` | varchar(100) | Y |  |  |  |
| 29 | `inserted_date` | datetime | Y |  |  |  |
| 30 | `updated_date` | datetime | Y |  |  |  |

### sgh-ocr-correspondence-htrx last_30days_portal_usage

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `converted_date` | date | Y |  |  |  |
| 2 | `document_count` | bigint | N | 0 |  |  |
| 3 | `page_count` | bigint | N | 0 |  |  |
| 4 | `validated_visit_count` | decimal(25,0) | Y |  |  |  |
| 5 | `reviewed_page_count` | decimal(25,0) | Y |  |  |  |
| 6 | `blank_page_count` | decimal(25,0) | Y |  |  |  |
| 7 | `assignee_count` | bigint | Y | 0 |  |  |
| 8 | `assigner_count` | bigint | Y | 0 |  |  |
| 9 | `unique_user_count` | bigint | Y | 0 |  |  |

### sgh-ocr-correspondence-htrx last_30days_portal_usage_by_users

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `assigned_date` | date | Y |  |  |  |
| 2 | `assigned_page_count` | bigint | N | 0 |  |  |
| 3 | `validated_visit_count` | decimal(25,0) | Y |  |  |  |
| 4 | `reviewed_page_count` | decimal(25,0) | Y |  |  |  |
| 5 | `blank_page_count` | decimal(25,0) | Y |  |  |  |
| 6 | `assignee_count` | bigint | Y | 0 |  |  |
| 7 | `assigner_count` | bigint | Y | 0 |  |  |
| 8 | `unique_user_count` | bigint | Y | 0 |  |  |

### sgh-ocr-correspondence-htrx last_3month_converted_data_after_0425

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `file_name` | varchar(255) | N |  |  |  |
| 3 | `page_number` | int | N |  |  |  |
| 4 | `page_range` | varchar(45) | Y | - |  |  |
| 5 | `convertedDate` | datetime | Y |  |  |  |
| 6 | `payer_name_uid` | varchar(255) | Y |  |  |  |
| 7 | `page_size` | varchar(255) | Y |  |  |  |
| 8 | `file_path` | varchar(255) | Y |  |  |  |
| 9 | `payer_tag` | varchar(255) | Y | - |  |  |
| 10 | `mailing_address` | varchar(255) | Y | - |  |  |
| 11 | `keyword_found` | tinyint(1) | Y | 0 |  |  |
| 12 | `visit_number` | varchar(45) | Y | - |  |  |
| 13 | `member_id` | varchar(45) | Y | - |  |  |
| 14 | `dos` | varchar(45) | Y | - |  |  |
| 15 | `carrier_code_list` | varchar(255) | Y | - |  |  |
| 16 | `patient_first_name` | varchar(45) | Y | - |  |  |
| 17 | `patient_middle_name` | varchar(45) | Y | - |  |  |
| 18 | `patient_last_name` | varchar(45) | Y | - |  |  |
| 19 | `insurance_name` | varchar(45) | Y | - |  |  |
| 20 | `group_number` | varchar(45) | Y | - |  |  |
| 21 | `charge_amount` | float | Y |  |  |  |
| 22 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 23 | `validation_type` | varchar(15) | Y | NOT VALIDATED |  |  |
| 24 | `validation_mode` | varchar(45) | Y |  |  |  |
| 25 | `validated_date` | varchar(45) | Y |  |  |  |
| 26 | `dob` | date | Y |  |  |  |
| 27 | `tracker_address` | varchar(255) | Y | - |  |  |
| 28 | `do_addresses_match` | varchar(255) | Y | - |  |  |
| 29 | `written_back` | varchar(255) | Y | - |  |  |
| 30 | `written_back_date` | date | Y |  |  |  |
| 31 | `identified_zip_code` | varchar(255) | Y |  |  |  |
| 32 | `correspondence_address` | varchar(255) | Y | - |  |  |
| 33 | `identified_po_box` | varchar(255) | Y | - |  |  |
| 34 | `reason_code` | varchar(45) | Y | - |  |  |
| 35 | `posting_status` | varchar(45) | Y | pending |  |  |
| 36 | `posted_address` | varchar(45) | Y | - |  |  |
| 37 | `posted_date` | varchar(45) | Y |  |  |  |
| 38 | `verified_by` | varchar(45) | Y | - |  |  |
| 39 | `key_word_list` | mediumtext | Y |  |  |  |
| 40 | `edit_reason` | mediumtext | Y |  |  |  |
| 41 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 42 | `assignee` | varchar(45) | Y |  |  |  |
| 43 | `assigner` | varchar(45) | Y |  |  |  |
| 44 | `assigned_date` | datetime | Y |  |  |  |
| 45 | `assignment_status` | tinyint | Y | 0 |  |  |
| 46 | `cpts` | json | Y |  |  |  |
| 47 | `icn` | varchar(255) | Y |  |  |  |
| 48 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 49 | `eob_required_phrases` | mediumtext | Y |  |  |  |
| 50 | `aim` | varchar(45) | Y |  |  |  |
| 51 | `attention` | varchar(45) | Y |  |  |  |
| 52 | `time_frame` | varchar(45) | Y |  |  |  |
| 53 | `wol` | varchar(45) | Y |  |  |  |
| 54 | `remark_desc` | varchar(255) | Y |  |  |  |
| 55 | `blank_page` | tinyint(1) | Y | 0 |  |  |
| 56 | `new_page_number` | int | Y |  |  |  |
| 57 | `total_refund_amount` | decimal(10,2) | Y |  |  |  |
| 58 | `is_escalated` | tinyint(1) | Y | 0 |  |  |
| 59 | `identified_keywords` | mediumtext | Y |  |  |  |
| 60 | `posting_categories` | json | Y |  |  |  |
| 61 | `reviewed_page` | tinyint | Y | 0 |  |  |
| 62 | `not_in_amd` | tinyint(1) | Y | 0 |  |  |
| 63 | `stamp_option` | varchar(255) | Y |  |  |  |
| 64 | `keyword_phrase_reason_code` | varchar(45) | Y |  |  |  |
| 65 | `keyword_phrase_remark_code` | varchar(45) | Y |  |  |  |
| 66 | `keyword_similarity_index` | double | Y |  |  |  |
| 67 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 68 | `escalation_category` | varchar(255) | Y |  |  |  |
| 69 | `escalation_queue` | varchar(255) | Y |  |  |  |
| 70 | `escalation_similarity_index` | double | Y |  |  |  |
| 71 | `deposit_date` | date | Y |  |  |  |
| 72 | `document_uploaded_date` | datetime | Y |  |  |  |
| 73 | `document_uploaded_by` | varchar(255) | Y |  |  |  |
| 74 | `llm_identified_reason_code` | varchar(45) | Y |  |  |  |
| 75 | `llm_identified_remark_code` | varchar(45) | Y |  |  |  |
| 76 | `display_file_name` | varchar(255) | Y |  |  |  |
| 77 | `check_number` | varchar(255) | Y |  |  |  |

### sgh-ocr-correspondence-htrx last_3months_validated_after_0425_reasoncode_analysis

_VIEW · — · View 'sgh-ocr-correspondence-htrx.last_3months_validated_after_0425_reasoncode_analysis' references invalid table(s) or column(s) or function(s) or definer/invoker of view lack rights to use them_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|

### sgh-ocr-correspondence-htrx level1_appeals_tracker

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `tracker_address_uid` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(11) | Y |  |  |  |
| 3 | `payer` | text | Y |  |  |  |
| 4 | `address_line_1` | text | Y |  |  |  |
| 5 | `plan_type` | text | Y |  |  |  |
| 6 | `appeal_type` | text | Y |  |  |  |
| 7 | `address_line_2` | text | Y |  |  |  |
| 8 | `preferred_method_of_submission` | text | Y |  |  |  |
| 9 | `tfl_for_appeal_dod` | text | Y |  |  |  |
| 10 | `tfl_for_appeal_dos` | text | Y |  |  |  |
| 11 | `cms_required` | text | Y |  |  |  |
| 12 | `review_form` | text | Y |  |  |  |
| 13 | `original_cms` | text | Y |  |  |  |
| 14 | `eob_required` | text | Y |  |  |  |
| 15 | `wol_form` | text | Y |  |  |  |
| 16 | `fax` | text | Y |  |  |  |
| 17 | `amd_payer_name` | text | Y |  |  |  |
| 18 | `amd_carrier_code` | text | Y |  |  |  |
| 19 | `zip` | text | Y |  |  |  |
| 20 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(tracker_address_uid)

### sgh-ocr-correspondence-htrx level1_appeals_tracker-bu

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | int | Y |  |  |  |
| 2 | `payer` | text | Y |  |  |  |
| 3 | `address_line_1` | text | Y |  |  |  |
| 4 | `plan_type` | text | Y |  |  |  |
| 5 | `appeal_type` | text | Y |  |  |  |
| 6 | `address_line_2` | text | Y |  |  |  |
| 7 | `preferred_method_of_submission` | text | Y |  |  |  |
| 8 | `tfl_for_appeal_dod` | text | Y |  |  |  |
| 9 | `tfl_for_appeal_dos` | text | Y |  |  |  |
| 10 | `cms_required` | text | Y |  |  |  |
| 11 | `review_form` | text | Y |  |  |  |
| 12 | `original_cms` | text | Y |  |  |  |
| 13 | `eob_required` | text | Y |  |  |  |
| 14 | `wol_form` | text | Y |  |  |  |
| 15 | `fax` | text | Y |  |  |  |
| 16 | `amd_payer_name` | text | Y |  |  |  |
| 17 | `amd_carrier_code` | text | Y |  |  |  |
| 18 | `zip` | text | Y |  |  |  |

### sgh-ocr-correspondence-htrx multiple_page_ocr_data_cache

_BASE TABLE · InnoDB · ~79,665 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `id` | bigint | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y |  | MUL |  |
| 3 | `file_name` | varchar(255) | Y |  | MUL |  |
| 4 | `page_number` | int | Y |  |  |  |
| 5 | `visit_number` | int | Y |  | MUL |  |
| 6 | `convertedDate` | datetime | Y |  | MUL |  |
| 7 | `carrier_code_list` | text | Y |  |  |  |
| 8 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 9 | `reason_code` | varchar(45) | Y |  |  |  |
| 10 | `page_group_start` | int | Y |  | MUL |  |
| 11 | `page_group_end` | int | Y |  |  |  |
| 12 | `ocr_string` | longtext | Y |  |  |  |
| 13 | `created_at` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |

**Indexes:** `idx_converted_date`(convertedDate); `idx_file_name`(file_name); `idx_license_key`(license_key); `idx_page_group`(page_group_start, page_group_end); `idx_visit_number`(visit_number); `PRIMARY` (unique)(id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`

### sgh-ocr-correspondence-htrx ocr_automated_keywords

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `keyword_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | N |  |  |  |
| 3 | `keyword_string` | varchar(255) | N |  |  |  |
| 4 | `added_date` | datetime | N | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 5 | `last_edited_date` | datetime | Y |  |  | on update CURRENT_TIMESTAMP |
| 6 | `added_by` | varchar(255) | N |  |  |  |
| 7 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(keyword_id)

### sgh-ocr-correspondence-htrx ocr_keyword_search_request_table

_BASE TABLE · InnoDB · ~293 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `request_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(50) | Y |  |  |  |
| 3 | `keywords` | json | Y |  |  |  |
| 4 | `requested_by` | varchar(45) | Y |  |  |  |
| 5 | `requested_date` | datetime | Y |  |  |  |
| 6 | `download_link` | mediumtext | Y |  |  |  |
| 7 | `keyword_logical_operator` | varchar(50) | Y |  |  |  |
| 8 | `status` | varchar(50) | Y |  |  |  |
| 9 | `file_name` | varchar(255) | Y |  |  |  |
| 10 | `error_details` | mediumtext | Y |  |  |  |
| 11 | `start_date` | datetime | Y |  |  |  |
| 12 | `end_date` | datetime | Y |  |  |  |
| 13 | `display_file_name` | varchar(255) | Y |  |  |  |
| 14 | `input_src` | varchar(45) | Y |  |  |  |
| 15 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(request_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`

### sgh-ocr-correspondence-htrx ocr_mf_address_match_count

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `week_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | N |  |  |  |
| 3 | `week` | varchar(45) | N |  |  |  |
| 4 | `year` | varchar(45) | N |  |  |  |
| 5 | `matching_address_count` | varchar(45) | N |  |  |  |
| 6 | `not_matching_address_count` | varchar(45) | N |  |  |  |
| 7 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(week_id)

### sgh-ocr-correspondence-htrx ocr_mf_batch_current_status

_BASE TABLE · InnoDB · ~5,289 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | Y |  |  |  |
| 2 | `batch_id` | int | N |  | PRI | auto_increment |
| 3 | `current_batch_status` | varchar(45) | N |  |  |  |
| 4 | `created_user` | varchar(45) | N |  |  |  |
| 5 | `last_modified_user` | varchar(45) | N |  |  |  |
| 6 | `batch_created_date` | datetime | N |  |  |  |
| 7 | `batch_last_modified_date` | datetime | N |  |  |  |
| 8 | `pms_posting_status` | varchar(45) | Y |  |  |  |
| 9 | `pms_posted_date` | date | Y |  |  |  |
| 10 | `successfully_posted_count` | int | Y | 0 |  |  |
| 11 | `failed_to_post_count` | int | Y | 0 |  |  |
| 12 | `batch_approved_date` | datetime | Y |  |  |  |
| 13 | `batch_type` | varchar(45) | Y |  |  |  |
| 14 | `display` | tinyint(1) | N | 1 |  |  |
| 15 | `qc_exclusions` | int | Y | 0 |  |  |

**Indexes:** `PRIMARY` (unique)(batch_id)

### sgh-ocr-correspondence-htrx ocr_mf_batch_details

_BASE TABLE · InnoDB · ~20,868 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(11) | Y |  |  |  |
| 3 | `batch_id` | int | N |  |  |  |
| 4 | `batch_status` | varchar(45) | N |  |  |  |
| 5 | `created_user` | varchar(45) | N |  |  |  |
| 6 | `batch_created_date` | datetime | N |  |  |  |
| 7 | `batch_last_modified_date` | datetime | N |  |  |  |
| 8 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id)
- _Inferred (high)_ `batch_id` → `ocr_mf_batch_current_status`

### sgh-ocr-correspondence-htrx ocr_mf_batch_transaction

_BASE TABLE · InnoDB · ~293,606 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `license_key` | int | N |  | PRI |  |
| 3 | `batch_id` | int | N |  | PRI |  |
| 4 | `transaction_id` | int | N |  | PRI |  |
| 5 | `mini_batch_id` | varchar(45) | Y |  |  |  |
| 6 | `visit_number` | int | Y |  |  |  |
| 7 | `deposit_date` | varchar(45) | Y |  |  |  |
| 8 | `batch_status` | varchar(45) | N |  |  |  |
| 9 | `pms_updated_status` | varchar(45) | N | PENDING_POSTING |  |  |
| 10 | `pms_updated_date` | datetime | Y |  |  |  |
| 11 | `pms_manually_updated_date` | datetime | Y |  |  |  |
| 12 | `last_modified_user` | varchar(45) | Y |  |  |  |
| 13 | `created_date` | datetime | Y |  |  |  |
| 14 | `last_modified_date` | datetime | Y |  |  |  |
| 15 | `posting_address` | mediumtext | Y |  |  |  |
| 16 | `posting_address_type` | varchar(45) | Y |  |  |  |
| 17 | `rcma_response` | text | Y |  |  |  |
| 18 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `auto_id_UNIQUE` (unique)(auto_id); `idx_transaction_batch`(transaction_id, batch_id); `PRIMARY` (unique)(license_key, batch_id, transaction_id)
- _Inferred (high)_ `batch_id` → `ocr_mf_batch_current_status`

### sgh-ocr-correspondence-htrx ocr_mf_carrier

_BASE TABLE · InnoDB · ~8,972 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | Y |  |  |  |
| 2 | `carrier_uid` | int | Y |  |  |  |
| 3 | `carrier_code` | varchar(45) | Y |  |  |  |
| 4 | `carrier_name` | varchar(45) | Y |  |  |  |
| 5 | `apt_ste` | varchar(45) | Y |  |  |  |
| 6 | `po_box` | varchar(45) | Y |  |  |  |
| 7 | `zip` | varchar(45) | Y |  |  |  |
| 8 | `city` | varchar(45) | Y |  |  |  |
| 9 | `state` | varchar(45) | Y |  |  |  |
| 10 | `area_code` | int | Y |  |  |  |
| 11 | `edicpid_number` | int | Y |  |  |  |
| 12 | `payer_id` | varchar(45) | Y |  |  |  |
| 13 | `payer_insertion` | varchar(45) | Y |  |  |  |
| 14 | `visit_number_regex_list` | varchar(1000) | Y | - |  |  |
| 15 | `subscriber_id_regex_list` | varchar(1000) | Y | - |  |  |
| 16 | `dos_regex_list` | varchar(1000) | Y | - |  |  |
| 17 | `icn_regex_list` | varchar(1000) | Y | - |  |  |
| 18 | `key_word_list` | mediumtext | Y |  |  |  |
| 19 | `display` | int | Y | 1 |  |  |

### sgh-ocr-correspondence-htrx ocr_mf_carrier_group_code_list

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `id` | int | N |  | PRI |  |
| 2 | `office_key` | varchar(45) | Y |  |  |  |
| 3 | `group_code` | varchar(45) | Y |  |  |  |
| 4 | `carrier_code_list` | text | Y |  |  |  |
| 5 | `updated_date` | varchar(45) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(id)

### sgh-ocr-correspondence-htrx ocr_mf_carrier_old

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `LicenseKey` | int | Y |  |  |  |
| 2 | `Carrier_UID` | int | Y |  |  |  |
| 3 | `CarrierCode` | text | Y |  |  |  |
| 4 | `CarrierName` | text | Y |  |  |  |
| 5 | `AptSte` | text | Y |  |  |  |
| 6 | `Address` | text | Y |  |  |  |
| 7 | `ZipCode` | int | Y |  |  |  |
| 8 | `City` | text | Y |  |  |  |
| 9 | `State` | text | Y |  |  |  |
| 10 | `AreaCode` | text | Y |  |  |  |
| 11 | `EDICPIDNumber` | int | Y |  |  |  |
| 12 | `PayorID` | text | Y |  |  |  |

### sgh-ocr-correspondence-htrx ocr_mf_clients

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `client_uid` | varchar(50) | N |  | PRI |  |
| 2 | `group_key` | int | Y |  |  |  |
| 3 | `license_key_list` | mediumtext | Y |  |  |  |
| 4 | `license_key_level_config` | text | Y |  |  |  |
| 5 | `is_cbo_enabled` | tinyint(1) | Y | 0 |  |  |
| 6 | `database_schema_name` | varchar(255) | Y |  |  |  |
| 7 | `status` | tinyint(1) | Y | 1 |  |  |
| 8 | `client_name` | varchar(255) | Y |  |  |  |
| 9 | `created_date` | datetime | Y |  |  |  |
| 10 | `policy` | mediumtext | Y |  |  |  |
| 11 | `additional_client_configs` | text | N |  |  |  |
| 12 | `cagc_config` | text | N |  |  |  |

**Indexes:** `PRIMARY` (unique)(client_uid)
- Referenced by: `ocr_mf_privileges`

### sgh-ocr-correspondence-htrx ocr_mf_coordinates

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | int | Y |  |  |  |
| 2 | `carrier_name` | text | Y |  |  |  |
| 3 | `zip` | text | Y |  |  |  |
| 4 | `carrier_code` | text | Y |  |  |  |
| 5 | `po_box` | int | Y |  |  |  |
| 6 | `city` | text | Y |  |  |  |
| 7 | `state` | text | Y |  |  |  |
| 8 | `segment_01_coordinates` | text | Y |  |  |  |
| 9 | `segment_02_coordinates` | text | Y |  |  |  |
| 10 | `segment_03_coordinates` | text | Y |  |  |  |
| 11 | `subscriber_id_rex` | text | Y |  |  |  |
| 12 | `patient_number_rex` | text | Y |  |  |  |
| 13 | `patient_name_rex` | text | Y |  |  |  |
| 14 | `date_rex` | text | Y |  |  |  |
| 15 | `date_format` | text | Y |  |  |  |
| 16 | `group_number_rex` | text | Y |  |  |  |
| 17 | `claim_number_rex` | text | Y |  |  |  |
| 18 | `charge_amount_rex` | text | Y |  |  |  |
| 19 | `created_date` | text | Y |  |  |  |
| 20 | `updated_date` | text | Y |  |  |  |
| 21 | `document_uid` | text | Y |  |  |  |
| 22 | `other_data` | text | Y |  |  |  |
| 23 | `letter_date_coordinates` | text | Y |  |  |  |
| 24 | `full_page_coordinates` | text | Y |  |  |  |
| 25 | `file_number_rex` | text | Y |  |  |  |
| 26 | `group_code` | text | Y |  |  |  |
| 27 | `display` | tinyint(1) | N | 1 |  |  |

### sgh-ocr-correspondence-htrx ocr_mf_escalation_mapping

_BASE TABLE · InnoDB · ~54 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(11) | N |  |  |  |
| 3 | `key_words_phrase` | text | N |  |  |  |
| 4 | `escalation_queue` | text | N |  |  |  |
| 5 | `escalation_category` | text | N |  |  |  |
| 6 | `status` | varchar(20) | N | ACTIVE |  |  |
| 7 | `comments` | text | Y |  |  |  |
| 8 | `last_modified_user` | varchar(45) | Y |  |  |  |
| 9 | `last_modified_date` | datetime | Y |  |  |  |

**Indexes:** `auto_id_UNIQUE` (unique)(auto_id); `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx ocr_mf_features

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `feature_id` | varchar(50) | N |  | PRI |  |
| 2 | `feature_type` | varchar(50) | Y |  |  |  |
| 3 | `feature_name` | varchar(255) | Y |  |  |  |
| 4 | `service` | varchar(50) | Y |  |  |  |
| 5 | `created_by` | varchar(250) | Y |  |  |  |
| 6 | `created_date` | datetime | Y |  |  |  |
| 7 | `last_modified_date` | datetime | Y |  |  |  |
| 8 | `last_modified_by` | varchar(250) | Y |  |  |  |
| 9 | `Status` | varchar(50) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(feature_id)
- Referenced by: `ocr_mf_privileges`

### sgh-ocr-correspondence-htrx ocr_mf_files_export

_BASE TABLE · InnoDB · ~3,787 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `export_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y |  |  |  |
| 3 | `file_name` | varchar(255) | Y |  |  |  |
| 4 | `file_type` | varchar(255) | Y |  |  |  |
| 5 | `export_type` | varchar(255) | Y |  |  |  |
| 6 | `export_status` | varchar(255) | Y |  |  |  |
| 7 | `export_date` | datetime | Y |  |  |  |
| 8 | `export_by` | varchar(255) | Y |  |  |  |
| 9 | `error_details` | mediumtext | Y |  |  |  |
| 10 | `file_size` | varchar(255) | Y |  |  |  |
| 11 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(export_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`

### sgh-ocr-correspondence-htrx ocr_mf_keywords

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | Y |  |  |  |
| 2 | `carrier_name` | text | Y |  |  |  |
| 3 | `reason_code` | text | Y |  |  |  |
| 4 | `document_uid` | text | Y |  |  |  |
| 5 | `keywords` | text | Y |  |  |  |
| 6 | `created_date` | text | Y |  |  |  |
| 7 | `updated_date` | text | Y |  |  |  |

### sgh-ocr-correspondence-htrx ocr_mf_llm_combination_success_stats

_BASE TABLE · InnoDB · ~76,076 rows · LLM combination success rate tracking per license_key_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | N |  | MUL |  |
| 3 | `reason_code` | varchar(45) | N |  |  |  |
| 4 | `carrier_code` | text | N |  |  |  |
| 5 | `matched_occurrences` | int | Y | 0 |  |  |
| 6 | `total_occurrences` | int | Y | 0 |  |  |
| 7 | `llm_identified_accuracy_percentage` | decimal(5,2) | Y | 0.00 |  |  |
| 8 | `window_start_date` | date | N |  | MUL |  |
| 9 | `window_end_date` | date | N |  |  |  |
| 10 | `week_number` | int | Y |  |  |  |
| 11 | `executed_date` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 12 | `last_updated_date` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |
| 13 | `created_date` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 14 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `idx_license_reason_carrier`(license_key, reason_code, carrier_code); `idx_window`(window_start_date, window_end_date); `PRIMARY` (unique)(auto_id); `uk_license_reason_carrier_combo` (unique)(license_key, reason_code, carrier_code, week_number)

### sgh-ocr-correspondence-htrx ocr_mf_onshore_carrier_codes

_BASE TABLE · InnoDB · ~61 rows · Onshore carrier codes that should be excluded from posting_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | N |  | MUL |  |
| 3 | `carrier_code` | varchar(255) | N |  | MUL |  |
| 4 | `status` | varchar(50) | N | ACTIVE | MUL |  |
| 5 | `created_date` | datetime | N | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 6 | `last_modified_by` | varchar(255) | N |  |  |  |
| 7 | `last_modified_date` | datetime | N | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |

**Indexes:** `idx_carrier_code`(carrier_code); `idx_license_key`(license_key); `idx_status`(status); `PRIMARY` (unique)(auto_id); `unique_license_carrier` (unique)(license_key, carrier_code)

### sgh-ocr-correspondence-htrx ocr_mf_page_visits

_BASE TABLE · InnoDB · ~2,936,615 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `page_id` | int | N |  | MUL |  |
| 3 | `visit_number` | varchar(45) | Y |  |  |  |
| 4 | `member_id` | varchar(45) | Y |  | MUL |  |
| 5 | `dos` | varchar(45) | Y |  |  |  |
| 6 | `default_record` | tinyint(1) | Y | 1 |  |  |
| 7 | `patient_first_name` | varchar(45) | Y |  |  |  |
| 8 | `patient_middle_name` | varchar(45) | Y |  |  |  |
| 9 | `patient_last_name` | varchar(45) | Y |  |  |  |
| 10 | `dob` | date | Y |  |  |  |
| 11 | `insurance_name` | varchar(45) | Y |  |  |  |
| 12 | `group_number` | varchar(45) | Y |  |  |  |
| 13 | `charge_amount` | float | Y |  |  |  |
| 14 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 15 | `validation_type` | varchar(15) | Y |  |  |  |
| 16 | `validation_mode` | varchar(45) | Y |  |  |  |
| 17 | `validated_date` | varchar(45) | Y |  |  |  |
| 18 | `reason_code` | varchar(45) | Y |  |  |  |
| 19 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 20 | `edit_reason` | text | Y |  |  |  |
| 21 | `cpts` | json | Y |  |  |  |
| 22 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 23 | `posting_categories` | json | Y |  |  |  |
| 24 | `icn` | varchar(255) | Y |  |  |  |
| 25 | `aim` | varchar(45) | Y |  |  |  |
| 26 | `attention` | varchar(45) | Y |  |  |  |
| 27 | `time_frame` | varchar(45) | Y |  |  |  |
| 28 | `wol` | varchar(45) | Y |  |  |  |
| 29 | `remark_desc` | varchar(255) | Y |  |  |  |
| 30 | `total_refund_amount` | decimal(10,2) | Y |  |  |  |
| 31 | `reviewed_page` | tinyint | Y |  |  |  |
| 32 | `not_in_amd` | tinyint(1) | Y | 0 |  |  |
| 33 | `stamp_option` | varchar(255) | Y |  |  |  |
| 34 | `keyword_phrase_reason_code` | varchar(45) | Y |  |  |  |
| 35 | `keyword_phrase_remark_code` | varchar(45) | Y |  |  |  |
| 36 | `keyword_similarity_index` | float | Y |  |  |  |
| 37 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 38 | `llm_identified_reason_code` | varchar(45) | Y |  |  |  |
| 39 | `llm_identified_remark_code` | varchar(45) | Y |  |  |  |
| 40 | `llm_identified_denial_codes_certainty` | float | Y |  |  |  |
| 41 | `llm_identified_visit` | varchar(45) | Y |  |  |  |
| 42 | `llm_validated_visit` | varchar(45) | Y |  |  |  |
| 43 | `llm_validation_mode` | varchar(45) | Y |  |  |  |
| 44 | `llm_validation_confirmation` | tinyint | Y |  |  |  |
| 45 | `license_key` | int | N |  |  |  |
| 46 | `file_name` | varchar(255) | Y |  | MUL |  |
| 47 | `page_number` | int | Y |  |  |  |
| 48 | `carrier_code_list` | varchar(255) | Y | - |  |  |
| 49 | `check_number` | varchar(45) | Y |  |  |  |
| 50 | `payment_code` | varchar(45) | Y |  |  |  |
| 51 | `payment_status` | varchar(45) | Y |  |  |  |
| 52 | `payment_source` | varchar(45) | Y |  |  |  |
| 53 | `patient_id` | varchar(45) | Y |  |  |  |
| 54 | `batch_type` | varchar(45) | Y |  |  |  |
| 55 | `current_batch_id` | varchar(45) | Y |  |  |  |
| 56 | `display` | tinyint(1) | N | 1 |  |  |
| 57 | `insurance_type` | varchar(20) | Y |  |  |  |

**Indexes:** `idx_member_id`(member_id); `idx_page_id_primary`(page_id, default_record, is_validated); `idx_page_visits_file_page_visit`(file_name, page_number, visit_number); `idx_visit_validation`(page_id, visit_number, is_validated, default_record); `PRIMARY` (unique)(auto_id)

- **FK** `page_id` → `ocr_mf_pdf_pages.auto_id` (ON DELETE CASCADE, ON UPDATE CASCADE)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`

### sgh-ocr-correspondence-htrx ocr_mf_pdf_details

_BASE TABLE · InnoDB · ~3,517 rows · table for uploaded file details_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `license_key` | varchar(11) | N |  | PRI |  |
| 3 | `file_name` | varchar(255) | N |  | PRI |  |
| 4 | `file_size` | int | N |  |  |  |
| 5 | `uploaded_date` | datetime | Y |  |  |  |
| 6 | `uploaded_week` | int | Y |  |  |  |
| 7 | `status` | varchar(45) | Y | Pending |  |  |
| 8 | `uploaded_by` | varchar(45) | Y |  |  |  |
| 9 | `identified_correspondences` | int | Y |  |  |  |
| 10 | `page_count` | int | Y |  |  |  |
| 11 | `blank_page_count` | int | Y |  |  |  |
| 12 | `final_page_count_without_blank` | int | Y |  |  |  |
| 13 | `lock_box_address` | varchar(255) | Y |  |  |  |
| 14 | `blank_column_list` | text | Y |  |  |  |
| 15 | `scrubbing_status` | varchar(50) | Y |  | MUL |  |
| 16 | `allocated_server` | varchar(255) | Y |  |  |  |
| 17 | `unblank_pdf_status` | tinyint(1) | Y |  |  |  |
| 18 | `display_file_name` | varchar(255) | Y |  |  |  |
| 19 | `input_src` | varchar(255) | Y |  |  |  |
| 20 | `genai_status` | varchar(45) | Y | PENDING |  |  |
| 21 | `check_number` | varchar(45) | Y |  |  |  |
| 22 | `deposit_date` | date | Y |  |  |  |
| 23 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `auto_id_UNIQUE` (unique)(auto_id); `idx_pdf_details_scrubbing_status`(scrubbing_status, license_key); `PRIMARY` (unique)(license_key, file_name)

### sgh-ocr-correspondence-htrx ocr_mf_pdf_pages

_BASE TABLE · InnoDB · ~3,279,919 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(11) | N |  | MUL |  |
| 3 | `file_name` | varchar(255) | N |  | MUL |  |
| 4 | `page_number` | int | N |  |  |  |
| 5 | `input_src` | varchar(255) | Y |  |  |  |
| 6 | `display_file_name` | varchar(255) | Y |  | MUL |  |
| 7 | `ocr_string` | text | Y |  |  |  |
| 8 | `convertedDate` | datetime | Y |  |  |  |
| 9 | `page_size` | varchar(45) | Y |  |  |  |
| 10 | `file_path` | varchar(255) | Y |  |  |  |
| 11 | `page_range` | varchar(45) | Y |  |  |  |
| 12 | `deposit_date` | date | Y |  |  |  |
| 13 | `payer_name_uid` | varchar(45) | Y | - |  |  |
| 14 | `payer_tag` | varchar(100) | Y | - |  |  |
| 15 | `payer_address` | varchar(500) | Y |  |  |  |
| 16 | `keyword_found_text` | text | Y |  |  |  |
| 17 | `keyword_found` | tinyint(1) | Y | 0 |  |  |
| 18 | `key_word_list` | varchar(255) | Y |  |  |  |
| 19 | `identified_keywords` | varchar(255) | Y |  |  |  |
| 20 | `mailing_address` | varchar(45) | Y | - |  |  |
| 21 | `tracker_address` | varchar(45) | Y | - |  |  |
| 22 | `correspondence_address` | varchar(255) | Y |  |  |  |
| 23 | `do_addresses_match` | varchar(45) | Y | - |  |  |
| 24 | `identified_zip_code` | varchar(45) | Y |  |  |  |
| 25 | `identified_po_box` | varchar(45) | Y |  |  |  |
| 26 | `posting_status` | varchar(45) | Y | pending | MUL |  |
| 27 | `posted_address` | varchar(45) | Y |  |  |  |
| 28 | `posted_date` | date | Y |  |  |  |
| 29 | `verified_by` | varchar(45) | Y | by_system |  |  |
| 30 | `assignee` | varchar(45) | Y |  |  |  |
| 31 | `assigner` | varchar(45) | Y |  |  |  |
| 32 | `assigned_date` | datetime | Y |  |  |  |
| 33 | `assignment_status` | tinyint(1) | Y | 0 |  |  |
| 34 | `posting_categories` | json | Y |  |  |  |
| 35 | `eob_required_phrases` | text | Y |  |  |  |
| 36 | `blank_page` | tinyint(1) | Y | 0 |  |  |
| 37 | `new_page_number` | varchar(11) | Y |  |  |  |
| 38 | `is_escalated` | int | Y |  |  |  |
| 39 | `escalation_category` | varchar(45) | Y |  |  |  |
| 40 | `escalation_queue` | varchar(45) | Y |  |  |  |
| 41 | `escalation_similarity_index` | float | Y |  |  |  |
| 42 | `reviewed_page` | tinyint(1) | Y | 0 |  |  |
| 43 | `not_in_amd` | tinyint(1) | Y | 0 |  |  |
| 44 | `stamp_option` | varchar(45) | Y |  |  |  |
| 45 | `document_uploaded_date` | datetime | Y |  |  |  |
| 46 | `document_uploaded_by` | varchar(45) | Y |  |  |  |
| 47 | `page_group_start` | int | Y |  |  |  |
| 48 | `page_group_end` | int | Y |  |  |  |
| 49 | `page_group_status` | varchar(11) | Y |  |  |  |
| 50 | `validated_visit_numbers` | json | Y |  |  |  |
| 51 | `eob` | tinyint(1) | N | 0 |  |  |
| 52 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `auto_id` (unique)(auto_id); `idx_assignment`(display_file_name, assignee, assignment_status, assigned_date); `idx_escalation`(license_key, page_group_status, escalation_category, escalation_queue); `idx_lk_assignee_uploaded`(license_key, assignee, document_uploaded_date); `idx_lk_uploaded`(license_key, document_uploaded_date); `idx_ocr_mf_pdf_pages_file_name_page_number`(file_name, page_number); `idx_page_group`(license_key, file_name, page_range, page_group_status, page_group_start, page_group_end); `idx_posting_status`(posting_status, posted_date, verified_by); `PRIMARY` (unique)(auto_id); `uk_license_file_page` (unique)(license_key, file_name, page_number)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`
- Referenced by: `ocr_mf_page_visits`

### sgh-ocr-correspondence-htrx ocr_mf_pdf_pages_converted

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  | PRI |  |
| 2 | `file_name` | varchar(255) | N |  | PRI |  |
| 3 | `page_number` | int | N |  | PRI |  |
| 4 | `ocr_string` | mediumtext | Y |  |  |  |
| 5 | `convertedDate` | datetime | Y |  |  |  |
| 6 | `payer_name_uid` | varchar(255) | Y |  |  |  |
| 7 | `page_size` | varchar(255) | Y |  |  |  |
| 8 | `file_path` | varchar(255) | Y |  |  |  |
| 9 | `payer_tag` | varchar(255) | Y | - |  |  |
| 10 | `mailing_address` | varchar(255) | Y | - |  |  |
| 11 | `keyword_found` | tinyint(1) | Y | 0 |  |  |
| 12 | `visit_number` | varchar(45) | Y | - |  |  |
| 13 | `member_id` | varchar(45) | Y | - |  |  |
| 14 | `dos` | varchar(45) | Y | - |  |  |
| 15 | `carrier_code_list` | varchar(255) | Y | - |  |  |
| 16 | `patient_first_name` | varchar(45) | Y | - |  |  |
| 17 | `patient_middle_name` | varchar(45) | Y | - |  |  |
| 18 | `patient_last_name` | varchar(45) | Y | - |  |  |
| 19 | `insurance_name` | varchar(45) | Y | - |  |  |
| 20 | `group_number` | varchar(45) | Y | - |  |  |
| 21 | `charge_amount` | float | Y |  |  |  |
| 22 | `is_validated` | tinyint(1) | Y | 0 |  |  |
| 23 | `validation_type` | varchar(15) | Y | NOT VALIDATED |  |  |
| 24 | `validation_mode` | varchar(45) | Y |  |  |  |
| 25 | `validated_date` | varchar(45) | Y |  |  |  |
| 26 | `keyword_found_text` | mediumtext | Y |  |  |  |
| 27 | `dob` | date | Y |  |  |  |
| 28 | `tracker_address` | varchar(255) | Y | - |  |  |
| 29 | `do_addresses_match` | varchar(255) | Y | - |  |  |
| 30 | `written_back` | varchar(255) | Y | - |  |  |
| 31 | `written_back_date` | date | Y |  |  |  |
| 32 | `identified_zip_code` | varchar(255) | Y |  |  |  |
| 33 | `correspondence_address` | varchar(255) | Y | - |  |  |
| 34 | `identified_po_box` | varchar(255) | Y | - |  |  |
| 35 | `page_range` | varchar(45) | Y | - |  |  |
| 36 | `reason_code` | varchar(45) | Y | - |  |  |
| 37 | `posting_status` | varchar(45) | Y | pending |  |  |
| 38 | `posted_address` | varchar(45) | Y | - |  |  |
| 39 | `posted_date` | varchar(45) | Y |  |  |  |
| 40 | `verified_by` | varchar(45) | Y | - |  |  |
| 41 | `key_word_list` | mediumtext | Y |  |  |  |
| 42 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 43 | `edit_reason` | mediumtext | Y |  |  |  |
| 44 | `assignee` | varchar(45) | Y |  |  |  |
| 45 | `assigner` | varchar(45) | Y |  |  |  |
| 46 | `assigned_date` | datetime | Y |  |  |  |
| 47 | `assignment_status` | tinyint | Y | 0 |  |  |
| 48 | `cpts` | json | Y |  |  |  |
| 49 | `icn` | varchar(255) | Y |  |  |  |
| 50 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 51 | `eob_required_phrases` | mediumtext | Y |  |  |  |
| 52 | `aim` | varchar(45) | Y |  |  |  |
| 53 | `attention` | varchar(45) | Y |  |  |  |
| 54 | `time_frame` | varchar(45) | Y |  |  |  |
| 55 | `wol` | varchar(45) | Y |  |  |  |
| 56 | `remark_desc` | varchar(255) | Y |  |  |  |
| 57 | `blank_page` | tinyint(1) | Y | 0 |  |  |
| 58 | `new_page_number` | int | Y |  |  |  |
| 59 | `total_refund_amount` | decimal(10,2) | Y |  |  |  |
| 60 | `is_escalated` | tinyint(1) | Y | 0 |  |  |
| 61 | `identified_keywords` | mediumtext | Y |  |  |  |
| 62 | `posting_categories` | json | Y |  |  |  |
| 63 | `reviewed_page` | tinyint | Y | 0 |  |  |
| 64 | `not_in_amd` | tinyint(1) | Y | 0 |  |  |
| 65 | `stamp_option` | varchar(255) | Y |  |  |  |
| 66 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 67 | `keyword_phrase_reason_code` | varchar(45) | Y |  |  |  |
| 68 | `keyword_phrase_remark_code` | varchar(45) | Y |  |  |  |
| 69 | `keyword_similarity_index` | double | Y |  |  |  |
| 70 | `escalation_category` | varchar(255) | Y |  |  |  |
| 71 | `escalation_queue` | varchar(255) | Y |  |  |  |
| 72 | `escalation_similarity_index` | double | Y |  |  |  |
| 73 | `deposit_date` | date | Y |  |  |  |
| 74 | `document_uploaded_date` | datetime | Y |  |  |  |
| 75 | `document_uploaded_by` | varchar(255) | Y |  |  |  |
| 76 | `display_file_name` | varchar(255) | Y |  |  |  |
| 77 | `check_number` | varchar(255) | Y |  |  |  |
| 78 | `llm_identified_reason_code` | varchar(45) | Y |  |  |  |
| 79 | `llm_identified_remark_code` | varchar(45) | Y |  |  |  |
| 80 | `llm_identified_denial_codes_certainty` | float | Y |  |  |  |
| 81 | `llm_identified_visit` | varchar(45) | Y |  |  |  |
| 82 | `llm_validated_visit` | varchar(45) | Y |  |  |  |
| 83 | `llm_validation_mode` | varchar(45) | Y |  |  |  |
| 84 | `llm_validation_confirmation` | tinyint | Y |  |  |  |
| 85 | `page_group_start` | int | Y |  |  |  |
| 86 | `page_group_end` | int | Y |  |  |  |
| 87 | `page_group_status` | varchar(45) | Y | OPEN |  |  |

**Indexes:** `PRIMARY` (unique)(license_key, file_name, page_number)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_range,visit_number,page_number,page_group_start` → `ocr_mf_rejected_transaction_summary`
- _Inferred (high)_ `license_key,file_name,page_range,visit_number,page_number,page_group_start` → `ocr_mf_transaction_summary`

### sgh-ocr-correspondence-htrx ocr_mf_posting_category

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `name` | varchar(45) | Y |  |  |  |
| 3 | `license_key` | int | Y |  |  |  |
| 4 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx ocr_mf_posting_details

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `posting_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y |  |  |  |
| 3 | `file_name` | varchar(45) | Y |  |  |  |
| 4 | `page_range` | varchar(45) | Y |  |  |  |
| 5 | `ocr_batch_id` | varchar(45) | Y |  |  |  |
| 6 | `check_authorization` | varchar(45) | Y |  |  |  |
| 7 | `visit` | int | Y |  |  |  |
| 8 | `carrier_code` | varchar(45) | Y |  |  |  |
| 9 | `total_payments` | int | Y |  |  |  |
| 10 | `payment_method` | varchar(45) | Y |  |  |  |
| 11 | `payment_source` | varchar(45) | Y |  |  |  |
| 12 | `disbursal_method` | varchar(45) | Y |  |  |  |
| 13 | `payment_code` | varchar(45) | Y |  |  |  |
| 14 | `deposit_date` | varchar(45) | Y |  |  |  |
| 15 | `notes` | mediumtext | Y |  |  |  |
| 16 | `procedure` | varchar(45) | Y |  |  |  |
| 17 | `allowed_amount` | float | Y |  |  |  |
| 18 | `reason_code_1` | varchar(45) | Y |  |  |  |
| 19 | `reason_code_1_amount` | float | Y |  |  |  |
| 20 | `reason_code_2` | varchar(45) | Y |  |  |  |
| 21 | `reason_code_2_amount` | float | Y |  |  |  |
| 22 | `icn` | varchar(255) | Y |  |  |  |
| 23 | `remark_codes` | varchar(255) | Y |  |  |  |
| 24 | `reason_code_3` | varchar(45) | Y |  |  |  |
| 25 | `reason_code_3_amount` | float | Y |  |  |  |
| 26 | `payment_status` | varchar(45) | Y |  |  |  |
| 27 | `writeoff_code` | varchar(45) | Y |  |  |  |
| 28 | `assignee` | varchar(45) | Y |  |  |  |
| 29 | `approved_by` | varchar(45) | Y |  |  |  |
| 30 | `created_date` | datetime | Y |  |  |  |
| 31 | `rcma_batch_id` | varchar(45) | Y |  |  |  |
| 32 | `is_rcma_accepted` | tinyint(1) | Y |  |  |  |
| 33 | `rcma_responded_date` | datetime | Y |  |  |  |
| 34 | `error_reason` | mediumtext | Y |  |  |  |
| 35 | `amd_batch_item_status` | varchar(45) | Y |  |  |  |

**Indexes:** `posting_id_UNIQUE` (unique)(posting_id); `PRIMARY` (unique)(posting_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `rcma_batch_id` → `rcma_batch_details`

### sgh-ocr-correspondence-htrx ocr_mf_privileges

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `privilege_id` | varchar(50) | Y |  |  |  |
| 2 | `role_fid` | varchar(50) | Y |  | MUL |  |
| 3 | `feature_fid` | varchar(50) | Y |  | MUL |  |
| 4 | `client_fid` | varchar(50) | Y |  | MUL |  |
| 5 | `created_by` | varchar(250) | Y |  |  |  |
| 6 | `created_date` | datetime | Y |  |  |  |
| 7 | `last_modified_date` | datetime | Y |  |  |  |
| 8 | `last_modified_by` | varchar(250) | Y |  |  |  |
| 9 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `client_fid`(client_fid); `feature_fid`(feature_fid); `role_fid`(role_fid)

- **FK** `role_fid` → `ocr_mf_roles.role_id` (ON DELETE RESTRICT, ON UPDATE RESTRICT)

- **FK** `feature_fid` → `ocr_mf_features.feature_id` (ON DELETE RESTRICT, ON UPDATE RESTRICT)

- **FK** `client_fid` → `ocr_mf_clients.client_uid` (ON DELETE RESTRICT, ON UPDATE RESTRICT)

### sgh-ocr-correspondence-htrx ocr_mf_reason_code_description_master

_BASE TABLE · InnoDB · ~394 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(50) | N |  | MUL |  |
| 3 | `code` | varchar(50) | N |  |  |  |
| 4 | `reason` | text | Y |  |  |  |
| 5 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id); `unique_key` (unique)(license_key, code)

### sgh-ocr-correspondence-htrx ocr_mf_reason_code_mapping

_BASE TABLE · InnoDB · ~168 rows · 				_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | Y | 141530 |  |  |
| 2 | `payer` | text | Y |  |  |  |
| 3 | `claim_appeal_denial` | text | Y |  |  |  |
| 4 | `key_words_phrase` | text | Y |  |  |  |
| 5 | `carc` | text | Y |  |  |  |
| 6 | `rarc` | text | Y |  |  |  |
| 7 | `comments` | text | Y |  |  |  |
| 8 | `id` | int | N |  | PRI | auto_increment |
| 9 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(id)

### sgh-ocr-correspondence-htrx ocr_mf_reason_description

_BASE TABLE · InnoDB · ~399 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `LicenseKey` | int | Y |  |  |  |
| 2 | `PaymentReason_UID` | int | Y |  |  |  |
| 3 | `Code` | text | Y |  |  |  |
| 4 | `Reason` | text | Y |  |  |  |
| 5 | `Display` | int | Y |  |  |  |

### sgh-ocr-correspondence-htrx ocr_mf_rejected_transaction_summary

_BASE TABLE · InnoDB · ~7,387 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `license_key` | varchar(11) | N |  | PRI |  |
| 3 | `file_name` | varchar(255) | N |  | PRI |  |
| 4 | `display_file_name` | varchar(255) | Y |  | MUL |  |
| 5 | `input_src` | varchar(255) | Y |  |  |  |
| 6 | `page_range` | varchar(255) | N |  | PRI |  |
| 7 | `visit_number` | int | N |  | PRI |  |
| 8 | `page_number` | int | N |  | PRI |  |
| 9 | `new_page_number` | varchar(11) | Y |  |  |  |
| 10 | `carrier_code_list` | text | Y |  |  |  |
| 11 | `charge_amount` | text | Y |  |  |  |
| 12 | `convertedDate` | varchar(255) | Y |  |  |  |
| 13 | `correspondence_address` | text | Y |  |  |  |
| 14 | `do_addresses_match` | text | Y |  |  |  |
| 15 | `dob` | text | Y |  |  |  |
| 16 | `dos` | text | Y |  |  |  |
| 17 | `file_path` | text | Y |  |  |  |
| 18 | `group_number` | text | Y |  |  |  |
| 19 | `identified_po_box` | text | Y |  |  |  |
| 20 | `identified_zip_code` | text | Y |  |  |  |
| 21 | `insurance_name` | text | Y |  |  |  |
| 22 | `is_validated` | int | Y |  |  |  |
| 23 | `keyword_found` | int | Y |  |  |  |
| 24 | `keyword_found_text` | text | Y |  |  |  |
| 25 | `member_id` | text | Y |  |  |  |
| 26 | `patient_first_name` | text | Y |  |  |  |
| 27 | `patient_last_name` | text | Y |  |  |  |
| 28 | `patient_middle_name` | text | Y |  |  |  |
| 29 | `payer_tag` | text | Y |  |  |  |
| 30 | `tracker_address` | text | Y |  |  |  |
| 31 | `validated_date` | text | Y |  |  |  |
| 32 | `pms_update_date` | text | Y |  |  |  |
| 33 | `current_posting_address` | varchar(255) | Y |  |  |  |
| 34 | `current_posting_address_type` | varchar(45) | Y |  |  |  |
| 35 | `current_batch_id` | varchar(45) | Y |  |  |  |
| 36 | `current_batch_status` | varchar(45) | Y |  |  |  |
| 37 | `pms_update_status` | varchar(45) | Y | PENDING_POSTING |  |  |
| 38 | `pms_manually_updated_date` | datetime | Y |  |  |  |
| 39 | `reason_code` | varchar(45) | Y |  |  |  |
| 40 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 41 | `assignee` | varchar(45) | Y |  |  |  |
| 42 | `assigner` | varchar(45) | Y |  |  |  |
| 43 | `assigned_date` | datetime | Y |  |  |  |
| 44 | `assignment_status` | tinyint | Y | 0 |  |  |
| 45 | `icn` | varchar(255) | Y |  |  |  |
| 46 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 47 | `aim` | varchar(45) | Y |  |  |  |
| 48 | `attention` | varchar(45) | Y |  |  |  |
| 49 | `time_frame` | varchar(45) | Y |  |  |  |
| 50 | `wol` | varchar(45) | Y |  |  |  |
| 51 | `remark_desc` | varchar(255) | Y |  |  |  |
| 52 | `is_escalated` | tinyint(1) | Y | 0 |  |  |
| 53 | `escalation_batch_id` | varchar(255) | Y |  |  |  |
| 54 | `posting_categories` | json | Y |  |  |  |
| 55 | `identified_keywords` | mediumtext | Y |  |  |  |
| 56 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 57 | `escalation_category` | varchar(255) | Y |  |  |  |
| 58 | `escalation_queue` | varchar(255) | Y |  |  |  |
| 59 | `deposit_date` | date | Y |  |  |  |
| 60 | `document_uploaded_date` | datetime | Y |  |  |  |
| 61 | `document_uploaded_by` | varchar(255) | Y |  |  |  |
| 62 | `page_group_start` | int | N |  | PRI |  |
| 63 | `page_group_end` | int | Y |  |  |  |
| 64 | `page_group_status` | varchar(45) | Y | CLOSED |  |  |
| 65 | `cpts` | json | Y |  |  |  |
| 66 | `check_number` | varchar(45) | Y |  |  |  |
| 67 | `payment_code` | varchar(45) | Y |  |  |  |
| 68 | `payment_status` | varchar(45) | Y |  |  |  |
| 69 | `payment_source` | varchar(45) | Y |  |  |  |
| 70 | `rejection_reason` | varchar(100) | Y |  |  |  |
| 71 | `rework_status` | varchar(45) | Y | PENDING_REWORK |  |  |
| 72 | `transaction_id` | int | Y |  | MUL |  |
| 73 | `transaction_batch_id` | varchar(45) | Y |  |  |  |
| 74 | `transaction_batch_status` | varchar(45) | Y |  |  |  |
| 75 | `display` | tinyint(1) | N | 1 |  |  |
| 76 | `insurance_type` | text | Y |  |  |  |

**Indexes:** `auto_id_UNIQUE` (unique)(auto_id); `idx_file_name`(display_file_name); `idx_transaction_id`(transaction_id); `PRIMARY` (unique)(license_key, file_name, page_range, visit_number, page_number, page_group_start)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`
- _Inferred (high)_ `escalation_batch_id` → `ocr_mf_transaction_escalation_batch_details`

### sgh-ocr-correspondence-htrx ocr_mf_roles

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `role_id` | varchar(50) | N |  | PRI |  |
| 2 | `role_name` | varchar(255) | Y |  |  |  |
| 3 | `created_by` | varchar(250) | Y |  |  |  |
| 4 | `created_date` | datetime | Y |  |  |  |
| 5 | `last_modified_date` | datetime | Y |  |  |  |
| 6 | `last_modified_by` | varchar(250) | Y |  |  |  |
| 7 | `Status` | varchar(50) | Y |  |  |  |
| 8 | `license_key` | varchar(50) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(role_id)
- Referenced by: `ocr_mf_privileges`

### sgh-ocr-correspondence-htrx ocr_mf_stamp_option_list

_BASE TABLE · InnoDB · ~6 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `id` | int | N |  | PRI |  |
| 2 | `name` | varchar(45) | Y |  |  |  |
| 3 | `license_key` | varchar(45) | Y |  |  |  |
| 4 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(id)

### sgh-ocr-correspondence-htrx ocr_mf_transaction_assignment

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `assignment_auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(11) | Y |  |  |  |
| 3 | `file_name` | text | Y |  |  |  |
| 4 | `page_range` | text | Y |  |  |  |
| 5 | `transaction_id` | int | Y |  |  |  |
| 6 | `assignee` | varchar(45) | Y |  |  |  |
| 7 | `assigner` | varchar(45) | Y |  |  |  |
| 8 | `assigned_date` | datetime | Y |  |  |  |
| 9 | `assignment_status` | tinyint | Y | 0 |  |  |
| 10 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(assignment_auto_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`

### sgh-ocr-correspondence-htrx ocr_mf_transaction_escalation_batch_details

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `escalation_batch_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y |  |  |  |
| 3 | `escalated_by` | varchar(45) | Y |  |  |  |
| 4 | `escalated_date_utc` | datetime | Y |  |  |  |
| 5 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `escalation_batch_id_UNIQUE` (unique)(escalation_batch_id); `PRIMARY` (unique)(escalation_batch_id)

### sgh-ocr-correspondence-htrx ocr_mf_transaction_summary

_BASE TABLE · InnoDB · ~618,609 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `license_key` | varchar(11) | N |  | PRI |  |
| 3 | `file_name` | varchar(255) | N |  | PRI |  |
| 4 | `page_range` | varchar(255) | N |  | PRI |  |
| 5 | `visit_number` | int | N |  | PRI |  |
| 6 | `page_number` | int | N | 0 | PRI |  |
| 7 | `carrier_code_list` | text | Y |  |  |  |
| 8 | `charge_amount` | text | Y |  |  |  |
| 9 | `convertedDate` | text | Y |  |  |  |
| 10 | `correspondence_address` | text | Y |  |  |  |
| 11 | `do_addresses_match` | text | Y |  |  |  |
| 12 | `dob` | text | Y |  |  |  |
| 13 | `dos` | text | Y |  |  |  |
| 14 | `file_path` | text | Y |  |  |  |
| 15 | `group_number` | text | Y |  |  |  |
| 16 | `identified_po_box` | text | Y |  |  |  |
| 17 | `identified_zip_code` | text | Y |  |  |  |
| 18 | `insurance_name` | text | Y |  |  |  |
| 19 | `is_validated` | int | Y |  |  |  |
| 20 | `keyword_found` | int | Y |  |  |  |
| 21 | `keyword_found_text` | text | Y |  |  |  |
| 22 | `member_id` | text | Y |  |  |  |
| 23 | `patient_first_name` | text | Y |  |  |  |
| 24 | `patient_last_name` | text | Y |  |  |  |
| 25 | `patient_middle_name` | text | Y |  |  |  |
| 26 | `payer_tag` | text | Y |  |  |  |
| 27 | `tracker_address` | text | Y |  |  |  |
| 28 | `validated_date` | text | Y |  |  |  |
| 29 | `pms_update_status` | varchar(255) | Y | PENDING_POSTING |  |  |
| 30 | `pms_update_date` | varchar(45) | Y |  |  |  |
| 31 | `pms_manually_updated_date` | datetime | Y |  |  |  |
| 32 | `current_posting_address` | varchar(255) | Y |  |  |  |
| 33 | `current_posting_address_type` | varchar(45) | Y |  |  |  |
| 34 | `current_batch_id` | varchar(45) | Y |  | MUL |  |
| 35 | `current_batch_status` | varchar(45) | Y |  |  |  |
| 36 | `reason_code` | varchar(45) | Y |  |  |  |
| 37 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 38 | `assignee` | varchar(45) | Y |  |  |  |
| 39 | `assigner` | varchar(45) | Y |  |  |  |
| 40 | `assigned_date` | datetime | Y |  |  |  |
| 41 | `assignment_status` | tinyint | Y | 0 |  |  |
| 42 | `icn` | varchar(255) | Y |  |  |  |
| 43 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 44 | `aim` | varchar(45) | Y |  |  |  |
| 45 | `attention` | varchar(45) | Y |  |  |  |
| 46 | `time_frame` | varchar(45) | Y |  |  |  |
| 47 | `wol` | varchar(45) | Y |  |  |  |
| 48 | `remark_desc` | varchar(255) | Y |  |  |  |
| 49 | `is_escalated` | tinyint | Y | 0 |  |  |
| 50 | `escalation_batch_id` | varchar(255) | Y |  |  |  |
| 51 | `posting_categories` | json | Y |  |  |  |
| 52 | `identified_keywords` | mediumtext | Y |  |  |  |
| 53 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 54 | `escalation_category` | varchar(255) | Y |  |  |  |
| 55 | `escalation_queue` | varchar(255) | Y |  |  |  |
| 56 | `deposit_date` | date | Y |  |  |  |
| 57 | `document_uploaded_date` | datetime | Y |  |  |  |
| 58 | `document_uploaded_by` | varchar(255) | Y |  |  |  |
| 59 | `display_file_name` | varchar(255) | Y |  |  |  |
| 60 | `input_src` | varchar(255) | Y |  |  |  |
| 61 | `page_group_start` | int | N |  | PRI |  |
| 62 | `page_group_end` | int | Y |  |  |  |
| 63 | `page_group_status` | varchar(45) | Y |  |  |  |
| 64 | `cpts` | json | Y |  |  |  |
| 65 | `check_number` | varchar(45) | Y |  |  |  |
| 66 | `payment_code` | varchar(45) | Y |  |  |  |
| 67 | `payment_status` | varchar(45) | Y |  |  |  |
| 68 | `payment_source` | varchar(45) | Y |  |  |  |
| 69 | `rejection_reason` | varchar(100) | Y |  |  |  |
| 70 | `new_page_number` | varchar(11) | Y |  |  |  |
| 71 | `display` | tinyint(1) | N | 1 |  |  |
| 72 | `insurance_type` | text | Y |  |  |  |
| 73 | `duplicate_status` | tinyint(1) | N | 0 |  |  |
| 74 | `duplicate_of_page_number` | int | Y |  |  |  |

**Indexes:** `auto_id_UNIQUE` (unique)(auto_id); `idx_esc_pgs_group`(license_key, page_group_status, file_name, page_group_start, page_group_end); `idx_summary_current_batch_id`(current_batch_id); `idx_summary_lk_escalation`(license_key, escalation_category, escalation_queue); `idx_summary_pagegroup_start_end`(license_key, file_name, page_group_start, page_group_end); `PRIMARY` (unique)(license_key, file_name, page_range, visit_number, page_number, page_group_start)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`
- _Inferred (high)_ `escalation_batch_id` → `ocr_mf_transaction_escalation_batch_details`

### sgh-ocr-correspondence-htrx ocr_mf_transaction_summary_copy

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N | 0 |  |  |
| 2 | `license_key` | varchar(11) | N |  |  |  |
| 3 | `file_name` | varchar(255) | N |  |  |  |
| 4 | `page_range` | varchar(255) | N |  |  |  |
| 5 | `visit_number` | int | N |  |  |  |
| 6 | `carrier_code_list` | text | Y |  |  |  |
| 7 | `charge_amount` | text | Y |  |  |  |
| 8 | `convertedDate` | text | Y |  |  |  |
| 9 | `correspondence_address` | text | Y |  |  |  |
| 10 | `do_addresses_match` | text | Y |  |  |  |
| 11 | `dob` | text | Y |  |  |  |
| 12 | `dos` | text | Y |  |  |  |
| 13 | `file_path` | text | Y |  |  |  |
| 14 | `group_number` | text | Y |  |  |  |
| 15 | `identified_po_box` | text | Y |  |  |  |
| 16 | `identified_zip_code` | text | Y |  |  |  |
| 17 | `insurance_name` | text | Y |  |  |  |
| 18 | `is_validated` | int | Y |  |  |  |
| 19 | `keyword_found` | int | Y |  |  |  |
| 20 | `keyword_found_text` | text | Y |  |  |  |
| 21 | `member_id` | text | Y |  |  |  |
| 22 | `patient_first_name` | text | Y |  |  |  |
| 23 | `patient_last_name` | text | Y |  |  |  |
| 24 | `patient_middle_name` | text | Y |  |  |  |
| 25 | `payer_tag` | text | Y |  |  |  |
| 26 | `tracker_address` | text | Y |  |  |  |
| 27 | `validated_date` | text | Y |  |  |  |
| 28 | `pms_update_status` | text | Y |  |  |  |
| 29 | `pms_update_date` | varchar(45) | Y | PENDING_POSTING |  |  |
| 30 | `pms_manually_updated_date` | datetime | Y |  |  |  |
| 31 | `current_posting_address` | varchar(255) | Y |  |  |  |
| 32 | `current_posting_address_type` | varchar(45) | Y |  |  |  |
| 33 | `current_batch_id` | varchar(45) | Y |  |  |  |
| 34 | `current_batch_status` | varchar(45) | Y |  |  |  |
| 35 | `reason_code` | varchar(45) | Y |  |  |  |
| 36 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 37 | `assignee` | varchar(45) | Y |  |  |  |
| 38 | `assigner` | varchar(45) | Y |  |  |  |
| 39 | `assigned_date` | datetime | Y |  |  |  |
| 40 | `assignment_status` | tinyint | Y | 0 |  |  |
| 41 | `icn` | varchar(255) | Y |  |  |  |
| 42 | `reason_remark_by_cpt` | json | Y |  |  |  |
| 43 | `aim` | varchar(45) | Y |  |  |  |
| 44 | `attention` | varchar(45) | Y |  |  |  |
| 45 | `time_frame` | varchar(45) | Y |  |  |  |
| 46 | `wol` | varchar(45) | Y |  |  |  |
| 47 | `remark_desc` | varchar(45) | Y |  |  |  |
| 48 | `is_escalated` | tinyint | Y | 0 |  |  |
| 49 | `escalation_batch_id` | varchar(255) | Y |  |  |  |
| 50 | `posting_categories` | json | Y |  |  |  |
| 51 | `identified_keywords` | mediumtext | Y |  |  |  |
| 52 | `available_carrier_code` | varchar(255) | Y |  |  |  |
| 53 | `escalation_category` | varchar(255) | Y |  |  |  |
| 54 | `escalation_queue` | varchar(255) | Y |  |  |  |
| 55 | `deposit_date` | date | Y |  |  |  |
| 56 | `document_uploaded_date` | datetime | Y |  |  |  |
| 57 | `document_uploaded_by` | varchar(255) | Y |  |  |  |
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `escalation_batch_id` → `ocr_mf_transaction_escalation_batch_details`

### sgh-ocr-correspondence-htrx ocr_mf_transaction_zip_export_log

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `export_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | N |  |  |  |
| 3 | `request_json` | json | Y |  |  |  |
| 4 | `exported_by` | varchar(45) | Y |  |  |  |
| 5 | `exported_date_utc` | datetime | Y |  |  |  |
| 6 | `export_status` | varchar(45) | Y |  |  |  |
| 7 | `error_details` | mediumtext | Y |  |  |  |
| 8 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `export_id_UNIQUE` (unique)(export_id); `PRIMARY` (unique)(export_id)

### sgh-ocr-correspondence-htrx ocr_mf_user_roles

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | UNI | auto_increment |
| 2 | `user_name` | varchar(255) | N |  | PRI |  |
| 3 | `application` | varchar(50) | N |  | PRI |  |
| 4 | `license_key` | varchar(50) | N |  | PRI |  |
| 5 | `role_id` | varchar(10) | N |  | PRI |  |
| 6 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(license_key, user_name, role_id, application); `uc_user_role_unique` (unique)(user_name, application, license_key, role_id); `uk_auto_id` (unique)(auto_id)
- _Inferred (high)_ `role_id` → `ocr_mf_roles`

### sgh-ocr-correspondence-htrx ocr_mf_user_roles_log

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `user_name` | varchar(255) | Y |  | MUL |  |
| 2 | `application` | varchar(50) | Y |  |  |  |
| 3 | `license_key` | varchar(50) | Y |  |  |  |
| 4 | `role_id` | varchar(10) | Y |  |  |  |
| 5 | `is_active` | tinyint(1) | Y | 1 |  |  |
| 6 | `changed_at` | timestamp | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |

**Indexes:** `uc_user_role_unique` (unique)(user_name, application, license_key, role_id)
- _Inferred (high)_ `role_id` → `ocr_mf_roles`
- _Inferred (high)_ `user_name,application,license_key,role_id` → `ocr_mf_user_roles`

### sgh-ocr-correspondence-htrx ocr_mf_vCustomCollectionWorksheet

_BASE TABLE · InnoDB · ~0 rows · table for master visit details_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `LicenseKey` | varchar(100) | N |  | PRI |  |
| 2 | `Carrier` | varchar(200) | Y |  |  |  |
| 3 | `DOS` | date | Y |  |  |  |
| 4 | `DOE` | date | Y |  |  |  |
| 5 | `ChartNumber` | varchar(100) | Y |  |  |  |
| 6 | `Patient_UID` | varchar(100) | Y |  |  |  |
| 7 | `Patient_Name` | varchar(100) | Y |  |  |  |
| 8 | `Patient_DOB` | date | Y |  |  |  |
| 9 | `VisitFID` | varchar(100) | N |  | PRI |  |
| 10 | `ACCESSION` | varchar(100) | Y |  |  |  |
| 11 | `ProviderProfile` | varchar(100) | Y |  |  |  |
| 12 | `BALANCE TYPE` | varchar(100) | Y |  |  |  |
| 13 | `STATUS` | varchar(100) | Y |  |  |  |
| 14 | `SECONDARY STATUS` | varchar(100) | Y |  |  |  |
| 15 | `CLAIM TYPE` | varchar(100) | Y |  |  |  |
| 16 | `WORK TYPE` | varchar(100) | Y |  |  |  |
| 17 | `FU STATUS` | varchar(100) | Y |  |  |  |
| 18 | `Ordering_Clinic_Name` | varchar(100) | Y |  |  |  |
| 19 | `Ordering_Clinic_ID` | varchar(100) | Y |  |  |  |
| 20 | `CommentCreatedDate` | varchar(100) | Y |  |  |  |
| 21 | `CreatedBy` | varchar(100) | Y |  |  |  |
| 22 | `TouchCount` | varchar(100) | Y |  |  |  |
| 23 | `TotalCharges` | varchar(100) | Y |  |  |  |
| 24 | `PatientBalance` | varchar(100) | Y |  |  |  |
| 25 | `InsuranceBalance` | varchar(100) | Y |  |  |  |
| 26 | `TotalBalance` | varchar(100) | Y |  |  |  |
| 27 | `InsurancePayment` | varchar(100) | Y |  |  |  |
| 28 | `PatientPayment` | varchar(100) | Y |  |  |  |
| 29 | `OtherPayment` | varchar(100) | Y |  |  |  |
| 30 | `WriteOffAmount` | varchar(100) | Y |  |  |  |
| 31 | `PostedDate` | date | Y |  |  |  |
| 32 | `ReferringProviderNPI` | varchar(100) | Y |  |  |  |
| 33 | `ORD LOCATION` | varchar(100) | Y |  |  |  |
| 34 | `Provider` | varchar(100) | Y |  |  |  |
| 35 | `First_Billed_Date` | date | Y |  |  |  |
| 36 | `First_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 37 | `First_Billed_Carrier_Category` | varchar(100) | Y |  |  |  |
| 38 | `First_Billed_Name` | varchar(100) | Y |  |  |  |
| 39 | `First_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 40 | `Last_Billed_Date` | date | Y |  |  |  |
| 41 | `Last_Billed_Carrier_Code` | varchar(100) | Y |  |  |  |
| 42 | `Last_Billed_Carrier_Category` | varchar(100) | Y |  |  |  |
| 43 | `Last_Billed_Name` | varchar(100) | Y |  |  |  |
| 44 | `Last_Billed_Subscriber_ID` | varchar(100) | Y |  |  |  |
| 45 | `SGH_RECEIVED_DATE` | date | Y |  |  |  |
| 46 | `Last_posted_CheckNumber` | varchar(100) | Y |  |  |  |
| 47 | `PendingResolution_Hold_Reason` | varchar(100) | Y |  |  |  |
| 48 | `CIP_STATUS` | varchar(100) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(LicenseKey, VisitFID)

### sgh-ocr-correspondence-htrx ocr_mf_write_off_codes

_BASE TABLE · InnoDB · ~258 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(255) | N |  | MUL |  |
| 3 | `write_off_code` | varchar(255) | N |  |  |  |
| 4 | `description` | text | Y |  |  |  |
| 5 | `is_active` | tinyint(1) | Y | 1 | MUL |  |
| 6 | `created_at` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |
| 7 | `updated_at` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED on update CURRENT_TIMESTAMP |

**Indexes:** `idx_is_active`(is_active); `idx_license_key`(license_key); `PRIMARY` (unique)(auto_id); `unique_license_write_off` (unique)(license_key, write_off_code)

### sgh-ocr-correspondence-htrx ocr_posting_request_details

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `object_id` | varchar(45) | N |  | PRI |  |
| 2 | `license_key` | int | Y |  |  |  |
| 3 | `ocr_batch_id` | varchar(45) | Y |  |  |  |
| 4 | `request_object` | json | Y |  |  |  |
| 5 | `requested_date` | datetime | Y |  |  |  |
| 6 | `response_object` | json | Y |  |  |  |
| 7 | `rcma_responded_date` | datetime | Y |  |  |  |
| 8 | `is_rcma_accepted` | tinyint(1) | Y |  |  |  |
| 9 | `primary_status` | varchar(45) | Y |  |  |  |
| 10 | `rcma_status` | tinyint(1) | Y |  |  |  |
| 11 | `rcma_batch_id` | varchar(45) | Y |  |  |  |
| 12 | `rcma_write_back_status` | varchar(45) | Y |  |  |  |
| 13 | `lock` | tinyint(1) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(object_id)
- _Inferred (high)_ `rcma_batch_id` → `rcma_batch_details`

### sgh-ocr-correspondence-htrx ocr_row_data

_BASE TABLE · InnoDB · ~0 rows · table for correapodance ocr results_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(100) | N |  | PRI |  |
| 2 | `page_start` | int | N |  | PRI |  |
| 3 | `document_name` | varchar(100) | N |  | PRI |  |
| 4 | `document_uid` | varchar(100) | Y |  |  |  |
| 5 | `carrier_code` | varchar(45) | Y |  |  |  |
| 6 | `page_end` | int | Y |  |  |  |
| 7 | `total_page_size` | varchar(45) | Y |  |  |  |
| 8 | `visit_number` | varchar(100) | Y |  |  |  |
| 9 | `insurance_name` | varchar(100) | Y |  |  |  |
| 10 | `check_number` | varchar(100) | Y |  |  |  |
| 11 | `icn` | varchar(100) | Y |  |  |  |
| 12 | `subscriber_id` | varchar(100) | Y |  |  |  |
| 13 | `group_number` | varchar(100) | Y |  |  |  |
| 14 | `last_name` | varchar(100) | Y |  |  |  |
| 15 | `first_name` | varchar(100) | Y |  |  |  |
| 16 | `middle_initial` | varchar(45) | Y |  |  |  |
| 17 | `cpt` | varchar(45) | Y |  |  |  |
| 18 | `charge_amount` | varchar(45) | Y |  |  |  |
| 19 | `dos` | date | Y |  |  |  |
| 20 | `reason_code` | varchar(45) | Y |  |  |  |
| 21 | `remark_code` | varchar(45) | Y |  |  |  |
| 22 | `denial_description` | varchar(250) | Y |  |  |  |
| 23 | `reason_code_ocr_text` | text | Y |  |  |  |
| 24 | `page_location` | varchar(200) | Y |  |  |  |
| 25 | `pdf_location` | varchar(100) | Y |  |  |  |
| 26 | `inserted_date` | datetime | Y |  |  |  |
| 27 | `updated_date` | datetime | Y |  |  |  |
| 28 | `letter_date` | text | Y |  |  |  |
| 29 | `full_page_ocr_text` | text | Y |  |  |  |
| 30 | `file_number` | text | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(license_key, page_start, document_name)

### sgh-ocr-correspondence-htrx ocr_user_features

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `user` | varchar(255) | N |  | PRI |  |
| 2 | `features` | varchar(255) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(user)

### sgh-ocr-correspondence-htrx posted_visit_counts_by_deposit_date

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `deposit_date` | date | Y |  |  |  |
| 3 | `validated_visit_count` | bigint | N | 0 |  |  |
| 4 | `escalated_count` | bigint | N | 0 |  |  |
| 5 | `posted_visit_count` | bigint | N | 0 |  |  |

### sgh-ocr-correspondence-htrx rcma_batch_details

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | int | Y |  |  |  |
| 2 | `rcma_batch_id` | varchar(45) | N |  | PRI |  |
| 3 | `rcma_batch_status` | varchar(45) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(rcma_batch_id)

### sgh-ocr-correspondence-htrx remark_codes_details

_BASE TABLE · InnoDB · ~1,089 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y | 141530 | MUL |  |
| 3 | `remark_code` | varchar(45) | Y |  |  |  |
| 4 | `description` | text | Y |  |  |  |
| 5 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `idx_remark_codes_license_key`(license_key); `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx sample

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `id` | int | N |  | PRI |  |
| 2 | `name` | varchar(45) | Y |  |  |  |
| 3 | `samplecol` | varchar(45) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(id)

### sgh-ocr-correspondence-htrx single_page_ocr_data

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `file_name` | varchar(255) | N |  |  |  |
| 3 | `page_number` | int | N |  |  |  |
| 4 | `convertedDate` | datetime | Y |  |  |  |
| 5 | `ocr_string` | text | Y |  |  |  |
| 6 | `carrier_code_list` | varchar(255) | Y | - |  |  |
| 7 | `reason_code` | varchar(45) | Y |  |  |  |
| 8 | `remark_codes_list` | varchar(255) | Y |  |  |  |

### sgh-ocr-correspondence-htrx system_event_logs

_BASE TABLE · InnoDB · ~39 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `log_id` | int | N |  | PRI | auto_increment |
| 2 | `event_name` | varchar(255) | N |  | MUL |  |
| 3 | `status` | enum('SUCCESS','FAILED') | N |  |  |  |
| 4 | `error_message` | text | Y |  |  |  |
| 5 | `executed_at` | datetime | Y | CURRENT_TIMESTAMP |  | DEFAULT_GENERATED |

**Indexes:** `idx_event_date`(event_name, executed_at); `PRIMARY` (unique)(log_id)

### sgh-ocr-correspondence-htrx user_action_log

_BASE TABLE · InnoDB · ~0 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `log_timestamp` | datetime | Y |  |  |  |
| 3 | `license_key` | int | Y |  |  |  |
| 4 | `username` | varchar(45) | Y |  |  |  |
| 5 | `level` | varchar(10) | Y |  |  |  |
| 6 | `message` | varchar(255) | Y |  |  |  |

**Indexes:** `PRIMARY` (unique)(auto_id)

### sgh-ocr-correspondence-htrx visit_audit_history_log

_BASE TABLE · InnoDB · ~58,270 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | varchar(100) | Y |  | MUL |  |
| 3 | `file_name` | varchar(45) | Y |  | MUL |  |
| 4 | `page_number` | int | Y |  | MUL |  |
| 5 | `visit_number` | int | Y |  | MUL |  |
| 6 | `data_value` | mediumtext | Y |  |  |  |
| 7 | `changed_by` | varchar(45) | Y |  |  |  |
| 8 | `validation_type` | varchar(45) | Y |  |  |  |
| 9 | `log_timestamp` | datetime | Y | CURRENT_TIMESTAMP | MUL | DEFAULT_GENERATED |
| 10 | `display` | tinyint(1) | Y | 1 |  |  |
| 11 | `display_file_name` | varchar(255) | Y |  |  |  |
| 12 | `input_src` | varchar(255) | Y |  |  |  |

**Indexes:** `idx_file_name`(file_name); `idx_license_key`(license_key); `idx_log_timestamp`(log_timestamp); `idx_page_number`(page_number); `idx_visit_number`(visit_number); `PRIMARY` (unique)(auto_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`

### sgh-ocr-correspondence-htrx visit_history_log

_BASE TABLE · InnoDB · ~2,016,131 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `auto_id` | int | N |  | PRI | auto_increment |
| 2 | `license_key` | int | Y |  | MUL |  |
| 3 | `file_name` | varchar(45) | Y |  |  |  |
| 4 | `page_number` | int | Y |  |  |  |
| 5 | `visit_number` | int | Y |  |  |  |
| 6 | `field_name` | varchar(45) | Y |  |  |  |
| 7 | `old_value` | mediumtext | Y |  |  |  |
| 8 | `new_value` | mediumtext | Y |  |  |  |
| 9 | `changed_by` | varchar(45) | Y |  |  |  |
| 10 | `validation_type` | varchar(45) | Y |  |  |  |
| 11 | `log_timestamp` | datetime | Y |  |  |  |
| 12 | `display` | tinyint(1) | N | 1 |  |  |
| 13 | `display_file_name` | varchar(255) | Y |  |  |  |
| 14 | `input_src` | varchar(255) | Y |  |  |  |

**Indexes:** `idx_vhl_lookup`(license_key, file_name, page_number, visit_number, field_name, log_timestamp); `PRIMARY` (unique)(auto_id)
- _Inferred (high)_ `license_key,file_name` → `eob_conversion_tracking`
- _Inferred (high)_ `license_key,file_name` → `ocr_mf_pdf_details`
- _Inferred (high)_ `license_key,file_name,page_number` → `ocr_mf_pdf_pages_converted`

## `sgh-ocr-posting-management` — table details

### sgh-ocr-posting-management multiple_page_ocr_data

_VIEW · — · VIEW_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `license_key` | varchar(11) | N |  |  |  |
| 2 | `file_name` | varchar(255) | N |  |  |  |
| 3 | `page_number` | int | N | 0 |  |  |
| 4 | `visit_number` | int | N |  |  |  |
| 5 | `convertedDate` | text | Y |  |  |  |
| 6 | `carrier_code_list` | text | Y |  |  |  |
| 7 | `remark_codes_list` | varchar(255) | Y |  |  |  |
| 8 | `page_group_start` | int | N |  |  |  |
| 9 | `page_group_end` | int | Y |  |  |  |
| 10 | `ocr_string` | text | Y |  |  |  |

### sgh-ocr-posting-management ocr_posting_request_details

_BASE TABLE · InnoDB · ~41,152 rows_

| # | Column | Type | Null | Default | Key | Extra |
|--:|---|---|:-:|---|:-:|---|
| 1 | `object_id` | varchar(45) | N |  | PRI |  |
| 2 | `license_key` | int | Y |  |  |  |
| 3 | `ocr_batch_id` | varchar(45) | Y |  |  |  |
| 4 | `request_object` | json | Y |  |  |  |
| 5 | `requested_date` | datetime | Y |  |  |  |
| 6 | `response_object` | json | Y |  |  |  |
| 7 | `rcma_responded_date` | datetime | Y |  |  |  |
| 8 | `is_rcma_accepted` | tinyint(1) | Y |  |  |  |
| 9 | `primary_status` | varchar(45) | Y |  |  |  |
| 10 | `rcma_status` | tinyint(1) | Y |  |  |  |
| 11 | `rcma_batch_id` | varchar(45) | Y |  |  |  |
| 12 | `rcma_write_back_status` | varchar(45) | Y |  |  |  |
| 13 | `lock` | tinyint(1) | Y |  |  |  |
| 14 | `attempt_count` | int | Y | 0 |  |  |
| 15 | `rcma_request_status_code` | varchar(45) | Y |  |  |  |
| 16 | `display` | tinyint(1) | N | 1 |  |  |

**Indexes:** `PRIMARY` (unique)(object_id)

## Routines

- `sgh-ocr-correspondence-htrx`.`pdf_status_update` (PROCEDURE)
- `sgh-ocr-correspondence-htrx`.`sp_calculate_llm_combination_success_rates` (PROCEDURE)
