# End-to-End Data Flow — SGH ML OCR (Frontend → Backend → Database)

> Synthesised from [frontend report](reports/frontend-ml-ng-frontend.md), [backend report](reports/backend-sgh-ml-ocr-service.md) and [DATABASE](DATABASE.md). Table access is inferred from code names (verify with `/trace-flow` before relying on it). Refresh: `/trace-flow`, `/update-docs`. Last updated: 2026-10-01 (no flow change; the OTHER client set is an analytics-side schema, see ANALYSIS.md).

## 1. System context

```
 Browser (Angular 15, ml-ng-frontend)
    │  HTTPS + OAuth2/PKCE Bearer token; snake_case REST; license_key on every call
    ▼
 FastAPI (sgh-ml-ocr-service main.py) ──► Auth service (token validation, 3600 s cache)
    │         │                    └──► SQS queues ──► listeners / Lambdas / external LLM
    │         ▼
    │   MySQL (RDS) — writer for transactions, reader for queries
    │   schemas: sgh-ocr-correspondence-htrx, sgh-ocr-posting-management
    ├──► S3 (KMS)  ◄── presigned multipart upload straight from browser
    └──► RCMA (PMS posting), Box, EOB converter
 OCR worker (ocr_converter.py): local ocrmypdf/Tesseract → DB
```

Cross-cutting: **multi-tenancy by `license_key`** (maps to a database and filter via `ocr_mf_clients`), **RBAC** (`F00xxx`/named features in `ocr_mf_roles/features/privileges`, checked by `MLAuthorize` + `api_feature_mapping.txt`; frontend `AuthorizationGuard`), **audit** (`visit_history_log`, `visit_audit_history_log`, `user_action_log` via SQS).

## 2. Pipeline stages

| # | Stage | Frontend screen → endpoint | Backend code | Tables (R/W) |
|---|---|---|---|---|
| 1 | **Ingest** | Upload files → `/get_if_filename_exists`, `/upload/start`, `/upload/part-urls`, S3 PUT, `/upload/complete`, `/update_status_and_uploaded_by` | S3 → Lambda (S3 listener) → SQS → `file_uploads_handling_sqs_listener` downloads to `documents/<lk>/input_pdf`; also Box sync / SFTP Lambda | W `ocr_mf_pdf_details`; EOB: `eob_conversion_tracking` |
| 2 | **OCR** | (status list) `/get_pdf_status_by_license_and_filters` | `ocr_converter.py` → `run_ocr_engine` → `MFPdfPagesConvertedService.bulk_insert` | W `ocr_mf_pdf_details` (status, page count), `ocr_mf_pdf_pages`, `ocr_mf_page_visits` |
| 3 | **Extraction** | — | `batch_summary_reader` (page ranges/groups), `mailing_address_verification`, `transaction_data.ocr_result_data_populater` (7 steps), `DuplicateDetectionService` | R/W `ocr_mf_pdf_pages`; R `ocr_mf_carrier`, tracker tables; W `ocr_mf_transaction_summary`; then file status Completed, converted file → S3 |
| 4 | **LLM enrichment** | — | Enqueue to LLM SQS; LLM calls `/get_scrubbing_status_for_llm`, `/fetch_ocr_records_for_llm`, then `/update_llm_identified_data`, `/update_llm_visit_denial_data`, `/update_llm_status`; re-runs populater | W `ocr_mf_pdf_pages`, `ocr_mf_page_visits`, `ocr_mf_carrier`, `ocr_mf_llm_combination_success_stats` |
| 5 | **Scrubbing** | Scrubbing view → `/get_pages_by_sheet`, `/update_scrubbing_blank_page`, `/complete_scrubbing` | `BlankPageService`, `ocr_result_data_populater(use_writer=True)`, blank-page-removal SQS | W `ocr_mf_pdf_pages`, `ocr_mf_pdf_details.scrubbing_status`, `ocr_mf_transaction_summary` |
| 6 | **Validation / review** | Processed visits + modal → `/get_processed_visits_by_filters`, `/validate_record`, `/save_validation`, `/update_*` (ICN, adjustment, remark, reason, other info, page state, page groups) | `OCRDataValidation` (external API), `MFPdfPagesConvertedService.update_visit_scoped_info`, `page_group_service` | R/W `ocr_mf_page_visits`, `ocr_mf_pdf_pages`; W `visit_audit_history_log`, `visit_history_log`, `user_action_log`, `icn_change_log` |
| 7 | **Escalation** | Escalations screen, visit-modal tab → `/update_escalation_params`, `/mark_trx_as_escalated`, `/get_escalation_records`, `/export_escalations`; keyword mapping master | `EscQueueAndCategoryService`; EOB converter push | W `ocr_mf_pdf_pages`/`ocr_mf_transaction_summary`; R `ocr_mf_escalation_mapping`; W `ocr_mf_transaction_escalation_batch_details`, `ocr_mf_files_export` |
| 8 | **Assignment** | OCR results → assignment modal → `/get_assigned_count`, `/assign_transactions` | `TransactionAssignmentService` | W `ocr_mf_transaction_assignment`, assignee on `ocr_mf_transaction_summary` |
| 9 | **Batch** | OCR results / Batch management → `/create_new_batch`, `/add_record_to_batch`, `/add_bulk_to_batch`, `/submit_batch`; auto path after scrubbing | `MFBatchDetailsService`; automated: `post_scrubbing_batch_processor` → `AutomatedBatchCreationService` | W `ocr_mf_batch_details` (history), `ocr_mf_batch_current_status` (open→pending→approved/reject→posted), `ocr_mf_batch_transaction` |
| 10 | **Approve & post** | Batch approval modal → `/bulk_batches_approve`; Rejected transactions → `/filter_rejected_transactions`, `/re_try_batch`, `/mark_trxs_manually_posted` | `BatchPostingService` → bulk-approve SQS → `rcma_batch_posting_handling_sqs_listener` (`PMSPostingService`: minibatch CSVs to S3; RCMA push when `rcma_support`); `posting_rcma_provider` Lambda polls results | R `ocr_mf_transaction_summary` + `ocr_mf_batch_transaction`; W `ocr_posting_request_details` (**posting-management schema**), `ocr_mf_batch_transaction`, `ocr_mf_transaction_summary`, `ocr_mf_rejected_transaction_summary`, `ocr_mf_posting_details`, `rcma_batch_details` |
| 11 | **Reporting** | Dashboard → `/carrier_count`, `/last_*`, `/daily_converted_summaries`, `/get_eob_stats`; Audit logs → `/filter_visit_changelogs` | dashboard services, `/update_daily_summaries` | R views + `daily_converted_summaries` |
| 12 | **Admin / master data** | Admin tabs, master files → `/create_client`, `/create_role`, `/update_adj_code_mapping`, `/upload_*_master`, tracker requests | admin/tracker services | `ocr_mf_clients/roles/features/privileges/user_roles`, `ocr_mf_carrier`, reason/remark/write-off tables, `avt_request(_log)`, `level1_appeals_tracker` |

## 3. Status lifecycles (from code names; confirm in DB)
- **File:** uploaded → In Progress → Completed (`ocr_mf_pdf_details.status`); scrubbing `IN_PROGRESS` → `COMPLETED`.
- **Page group:** open → closed → reopened (`page_group_status`).
- **Batch:** open → pending → approved | reject → posted (`ocr_mf_batch_current_status.current_batch_status`).
- **Posting request:** SAVED / RCMA_SAVED → RCMA accepted/rejected (`ocr_posting_request_details`); rejects copied to `ocr_mf_rejected_transaction_summary`.

## 4. Real-time (OLTP) hot paths
- Work queues: filter by `license_key` + status columns (`assignment_status`, `posting_status`, `page_group_status`) on `ocr_mf_pdf_pages` / `ocr_mf_transaction_summary`.
- Read-after-write: use the **writer** session (replica lag); otherwise readers.
- Heavy rows: `ocr_string` in `ocr_mf_pdf_pages`, request/response objects in `ocr_posting_request_details`; avoid `SELECT *`.
- Dashboards hit views on the reader; prefer pre-aggregated `daily_converted_summaries`.

## 5. Known inconsistencies / risks
- Integrity is app-enforced (4 FKs only). `license_key` type is string vs int across layers. `file_name` with vs without `.pdf`.
- `ocr_posting_request_details` exists in both schemas (live data only in `sgh-ocr-posting-management`).
- LLM callback routes skip `MLAuthorize` (token auth only). `posting` sleeps 60 s per minibatch in the listener.
- Frontend: `HttpRequestInterceptor` registered twice; client secret used in a browser Basic header; frontend CLAUDE.md stale on admin routes/uploads.
- Backend: `main.py` 4.7k-line monolith; tests stale; no migrations (`create_all` at startup); per-env Lambda copies drift.

## 6. Maintenance
Update this file whenever a report in `docs/reports/` is refreshed (`/refresh-report`) or the schema changes (`/refresh-db-docs`). Use `/trace-flow <endpoint|table|screen>` to verify or extend any row above, then edit the row in place.

## Fields needed to post (RCMA payload built by the posting service)
Source: `sgh-ml-ocr-service` `services/ocr_posting_service.py` (`fetch_data_from_transaction_summary`, `modify_dataframe`, `add_cpt_level_records`, `cpts_with_reason_code`), `configs/posting/posting_config.py` (`required_columns`, note formatters), `services/rcma/denial_posting_service.py`. Checked 2026-11-09. One batch row = one visit, expanded to ONE POSTING ROW PER CPT; at most 4,500 CPT rows per mini-batch.
| Posting field | Comes from | Notes |
|---|---|---|
| TransactionId, License Key (officeKey), Visit | `transaction_summary.auto_id`, `license_key`, `visit_number` | identity / routing |
| Check/Authorization # | `check_number` | filled by the validate/save path (fallback when blank) |
| Deposit Date | `deposit_date` | reformatted `m/d/yyyy`; also written back to the batch row |
| Payment Code | `payment_code`, else client default | on save derived from coverage -> payment code map (`main.py` ~l.761); LLM path leaves it blank, the client default fills it at posting |
| Payment Status, Payment Source | `payment_status`, `payment_source`, else client default | same override rule |
| Payment Method, Disbursal Method #, Total Payments | client defaults (`ocr_mf_clients.additional_client_configs`) | always set from the client config |
| Carrier Code | `carrier_code_list` | |
| ICN# | `icn` | whitespace stripped; not enforced by the posting service (the note shows "NO ICN"), but required by the auto-batch gate, and every posted visit has one in the data |
| Procedure | keys of `cpts` | CPT markers containing `#` are skipped |
| Allowed Amount | per-CPT charge from `cpts`, or the AMD allowed amount when the client is set to use it (falls back to charge) | `charge_amount` is only the visit-level value |
| Reason Code 1-3 and amounts | `reason_remark_by_cpt[].reason_code` (comma split, max 3) | amount split 1 code 100%, 2 codes 50/50, 3 codes 30/30/40. **A CPT with an empty reason code is dropped from the posting.** The visit-level `reason_code` is not what is posted. |
| Remark Codes | `reason_remark_by_cpt[].remark_codes` | optional |
| WriteOff Code 1-3, WriteOff Amount 1-3 | `reason_remark_by_cpt[].write_off_history`, else `WOINS` / client default, amount 0 | |
| Notes | per-licence formatter (display file name, page range, ICN or "NO ICN", assignee, remark, posting address, AIM, attention, time frame, WOL, remark desc) | a licence without a formatter posts without notes (error logged only) |
| Payment Status / row | `Payment Status` | |
- **Failure behaviour:** an exception while expanding a visit marks its batch row and summary row `REJECTED` (`update_transaction_summary_and_batch_transaction`). RCMA's own validation happens in the external service and is not visible in this repo (*unverified*; reasons are stored as `rcma_response`).

