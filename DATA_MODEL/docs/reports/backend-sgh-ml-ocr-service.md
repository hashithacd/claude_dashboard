# Report: Backend (`sgh-ml-ocr-service`)

- **Source:** `C:\Users\chathurangad\SGH_ALL_PROJECTS\sgh-ml-ocr-service` (paths below relative to `src/`)
- **Captured:** 2026-10-01 (read-only exploration; no secrets recorded). Table read/write claims are inferred from names and snippets, so items marked *unverified* need a code check.
- **Refresh:** run `/refresh-report backend`
- **Related:** [frontend report](frontend-ml-ng-frontend.md), [DATAFLOW](../DATAFLOW.md), [DATABASE](../DATABASE.md)

## 1. Stack, processes, layout
- Python 3.10 (CI; README's 3.7.3 is stale). FastAPI 0.103 + uvicorn, SQLAlchemy 1.4 (sync pymysql) + aiomysql, pydantic 2.
- OCR/PDF: ocrmypdf, pytesseract, Wand/ImageMagick, Ghostscript, PyMuPDF, pypdfium2, pdfplumber, PyPDF2. Integrations: boto3, `box-sdk-gen`, PyJWT, `schedule`.
- **No single start command.** Each entry point does `import bootstrap` first and is launched by `scripts/server_start.sh` (`nohup python3 <x>.py`, from `src/`):

| Process | File | Role |
|---|---|---|
| API | `main.py` (4.7k lines, all routes) | HTTP API |
| OCR worker | `ocr_converter.py` | Polls `documents/<lk>/input_pdf/`, OCR, DB inserts, sleeps 60 s |
| Upload listener | `file_uploads_handling_sqs_listener.py` | SQS → download from S3 to input folder (throttle when >2 pending) |
| Posting listener | `rcma_batch_posting_handling_sqs_listener.py` | Bulk-approve queue → RCMA posting |
| Post-scrubbing | `post_scrubbing_batch_processor_sqs_listener.py` | Automated batch creation |
| Audit writers | `visit_history_log_sqs_listener.py`, `user_action_log_sqs_listener.py` | Log tables |

- Deploy: Bitbucket pipeline → CodeDeploy (`appspec.yml`, hooks `scripts/server_{stop,start,validate}.sh`). Hosts are pinned to roles by hard-coded IPs (API + 4 listeners on specific hosts; others run converter + upload listener).
- Local: `pip install -r requirements.txt`, `cp src/.env.example src/.env` (`PROFILE=dev|qa` + AWS keys), run from `src/`; Windows needs ImageMagick + Ghostscript.
- Layout: `main.py`, `bootstrap.py`, `configs/`, `dto/{request,response}`, `enums/`, `models/` (ORM per table), `repositories/`, `services/`, `modules/` (`file_operations.py` OCR, `remote_storage/` Box), `utils/` (auth, aws, sql, s3, sqs, logger, rcma, pdf), `lambda_codes/` (per-env Lambda copies), `scripts/`, `manual/`. Legacy top-level scripts: `payer_*.py`, `visit_identification.py`, `reasoncode_identifier.py`, `escalation_mapping_identifier.py`, `ocr_data_validation.py`, `transaction_data.py`, `batch_summary_reader.py`, `mailing_address_verification.py`.
- Tests: minimal `unittest` under `tests/` plus a locust file; the race-condition test imports modules that no longer exist (stale).

## 2. API routes (all in `main.py`)
Auth: `Depends(token_validator_object.is_token_valid)` (validates token against the auth service, cached 3600 s) + `MLOCRAuth.MLAuthorize(license_key, token, 'OCR', path)` mapping the path to feature IDs in `api_feature_mapping.txt`. `log_user_action` → user-action SQS.

| Group | Routes |
|---|---|
| Health/users/auth | GET `/health` (no auth), `/get_usernames_by_client`, `/get_auth_features/`, `/get_clients`, `/clients`, `/get_roles/{client}`; POST `/get_auth_client_info` |
| Files/documents | GET `/get_pdf_status_by_license_and_filters`, `/get_if_filename_exists`, `/get_records_by_file_name_matching_keyword`, `/get_file_exports`, `/last_file_upload_date`, `/last_ocr_date`; PUT `/update_status_and_uploaded_by`; POST `/download-csv`, `/upload/start`, `/upload/part-urls`, `/upload/complete` (S3 multipart, presigned) |
| Visits/validation | GET `/get_processed_visits_by_filters`, `/get_ai_suggestions_for_page`, `/record_by_primary_key`, `/filter_transactions`, `/transactions_by_auto_id`, `/get_visit_scoped_info`, `/get_rework_visit_scoped_info`, `/get_visit_history`, `/get_visits_for_transaction`, `/get_page_groups_for_trx`, `/page_group_reopen_conditions`, `/get_pages_by_sheet`; POST `/validate_record` (external validation API), `/save_validation`, `/update_visit_scoped_info`, `/update_reviewed_page`, `/update_page_group_status`, `/reopen_page_group`, `/update_posting_ctgs_trx`, `/update_not_in_amd`, `/update_stamp_option`; PUT `/update_rework_visit_scoped_info`; DELETE `/remove_visit` |
| Scrubbing | POST `/update_scrubbing_blank_page`, `/complete_scrubbing`; GET `/get_unblank_pdf_availability` |
| Assignment | POST `/assign_transactions`, `/get_assigned_count` |
| Batches | GET `/batch_details_filter`, `/get_records_of_the_batch`, `/open_batch_exists`, `/filter_rejected_transactions`, `/manual_rejected_handling`, `/tracker_address_filter`; POST `/get_batches_by_status`, `/create_new_batch`, `/add_record_to_batch`, `/add_bulk_to_batch`, `/submit_batch`, `/bulk_batches_approve`, `/re_try_batch`, `/reject_transactions_from_batch`, `/remove_transactions_from_batch`, `/download_batch_details_csv`, `/mark_trxs_manually_posted`, `/insert_tracker_address`; PUT `/update_tracker_address` |
| Tracker (AVT) | POST `/request_tracker_update`, `/approve_tracker_request`, `/reject_tracker_request`; GET `/get_tracker_requests`, `/get_tracker_request_info`, `/get_pending_request_count` |
| Master data | GET `/get_reason_codes_list`, `/get_remark_codes_list`, `/get_write_off_code_list`, `/get_keywords_list`, `/get_posting_ctgs`, `/get_stamp_option_list`, `/get_carrier_code`; POST `/upload_reason_code_master`, `/upload_carrier_master`, `/upload_remark_code_master` |
| Adjustment/escalation mapping | GET `/get_adj_code_mappings`, `/get_esc_params_values`, `/get_esc_phrase_mappings`; POST `/update_adj_code_mapping`, `/update_esc_phrase_mapping`, `/update_esc_phrase_mapping_status`; DELETE `/delete_esc_phrase_mapping` |
| Escalation | POST `/update_escalation_params` (pushes to EOB converter), `/export_escalations`, `/mark_records_as_escalated`; GET `/get_escalation_records` |
| **LLM callbacks** (token auth only, **no MLAuthorize**) | GET `/get_scrubbing_status_for_llm`, `/fetch_ocr_records_for_llm`; POST `/update_llm_identified_data`, `/update_llm_visit_denial_data`, `/update_llm_status` |
| Keyword search / zip export | GET `/user_keyword_input/`, `/filter_keyword_search_requests`, `/filter_zip_export_history`; POST `/create_keyword_search_request`, `/initiate_zip_export` |
| Dashboard | GET `/total_not_identify_and_identify_visit`, `/carrier_count`, `/last_3month_*`, `/daily_converted_summaries`; POST `/update_daily_summaries` |
| Admin | clients/accounts: `/get_filtered_clients`, `/get_filtered_accounts`, `/get_client_properties`, `/create_client`, `/create_account`, `/update_client`, `/update_account`; features/roles: `/get_features`, `/get_feature_tree`, `/get_filtered_roles`, `/license_keys_for_roles`, `/get_privilege_mapping`, `/create_feature`, `/create_role`, `/update_feature`, `/update_role` |
| EOB | GET `/get_eob_records`, `/is_eob_exist`, `/get_eob_stats`; POST `/create_eob_upload_metadata`; PUT `/update_eob_file_status`, `/transfer_x12_835` |
| Audit | GET `/get_visit_history_logs`, `/filter_visit_changelogs` |
| Box remote storage | POST/GET/PUT/DELETE `/…_remote_storage_config(s)` |

Middleware: request logger, CORS (`CORS_ORIGINS`), HSTS. Startup: `DatabaseManager.initialize_database_tables()` (SQLAlchemy `create_all`; **no migrations**) and the scheduler.

## 3. Layers, jobs, integrations
- Layers: route (also holds inline logic) → `services/*` → `repositories/*` (partial; many services query ORM directly) → `models/*`. Sessions: `utils/sql/common_session.py::get_session(type="READER"|"WRITER", license_key=...)`.
- SQS producers (mostly FIFO): keyword search, batch transmission inbound, transaction zip export, blank-page removal, post-scrubbing, page-group splitting, LLM data retriever, bulk batch approve, upload load-balance, visit-history log, user-action log.
- Background: `LicenseKeyConfigSync` polls DB every 300 s to refresh the license-key map; Box sync scheduler (`modules/remote_storage/scheduler.py`, one job per client).
- Lambdas (`lambda_codes/`, per-env copies dqs/qa/prod): S3 listener (event → SQS + insert into `ocr_mf_pdf_details`), eob-upload/era-conversion listeners, keyword_search, transaction-zip-export, blank-page-removal, SFTP ingest, `posting_rcma_provider` (polls RCMA, updates `ocr_posting_request_details`, `ocr_mf_batch_transaction`, `ocr_mf_transaction_summary`, `ocr_mf_rejected_transaction_summary`).
- External: S3 (KMS SSE, presigned multipart), SQS, Secrets Manager, local OCR (ocrmypdf/Tesseract, **not Textract**), external LLM service (SQS + `/…_for_llm` callbacks), RCMA PMS, Box, auth service, EOB converter, customer-record validation API.

## 4. Config and DB
- `bootstrap.py` order: dotenv (`PROFILE`, AWS keys only) → `configs/app_config.py` (non-secret per-profile) → Secrets Manager hydrate (`/dev|qa|prod/ml/ocrs3listener`, exits on failure) → `LicenseKeyConfigLoader` (reads `ocr_mf_clients`) → background sync. `bootstrap` must be the first project import.
- Env key **names**: DB (`MYSQL_HOST`, `MYSQL_READER_HOST`, `DATABASE`, `HTRX_DATABASE`, `MYSQL_PORT`, `MYSQL_USER_NAME`, password), S3 (`S3_*`, `LISTENER_BUCKET_NAME`, `AWS_KMS_KEY_ARN`), per-queue SQS keys (`*_SQS_ACCESS_KEY/SECRET_KEY/REGION/URL`), RCMA (`rcma_*`), auth, `BOX_CREDENTIALS_ENCYPTION_KEY` (typo is in code), pool settings, `CORS_ORIGINS`, `CLIENT_KEYS`.
- DB: `utils/sql/engine_creation.py::DatabaseManager` keeps singleton reader/writer engines for the main and `htrx` schemas; SSL enforced with the RDS CA bundle; `pool_pre_ping=True`. Schema per client from `LicenseKeyConfig.license_key_map[lk]["database"]`, and per-client filter from `["filter"]`.

## 5. Gotchas
- Use the **writer** session right after writes (e.g. `complete_scrubbing` uses `use_writer=True`) to avoid replica lag.
- `license_key` is a string in config but an int in some DTOs/columns; always go through `get_session(license_key=...)`.
- `file_name` handling is inconsistent: some functions take a basename, the DB stores `.pdf`; code strips/appends by hand.
- RCMA posting: dev/qa force license key 991264; a `sleep(60)` per minibatch blocks the listener; `object_id = <batch>_<n>`; existing minibatches are skipped (idempotent).
- `MLAuthorize` must be called per route, and new routes need an entry in `api_feature_mapping.txt`. LLM callback routes skip it.
- `main.py` duplicates handler names (`get_clients`, `carrier_count`), but paths differ so FastAPI still works. Lambda code is duplicated per env and deployed separately.
- No CLAUDE.md, linter, or reliable tests in the backend repo. Pre-commit hook blocks `.env`.
