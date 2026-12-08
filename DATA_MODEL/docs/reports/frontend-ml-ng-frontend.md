# Report: Frontend (`ml-ng-frontend`)

- **Source:** `C:\Users\chathurangad\SGH_ALL_PROJECTS\ml-ng-frontend`
- **Captured:** 2026-10-01 (read-only exploration; no secrets recorded)
- **Refresh:** run `/refresh-report frontend` (re-explores and overwrites this file)
- **Related:** [backend report](backend-sgh-ml-ocr-service.md), [DB documentation](../../DATABASE_DOCUMENTATION.md)

## 1. Stack, commands, layout
- Angular 15.2 NgModule app (no standalone components, no signals); Material/CDK 15, RxJS 7.8, TypeScript 4.9, Karma/Jasmine.
- Libraries: sweetalert2, @swimlane/ngx-charts, chart.js 4.4, ng2-pdf-viewer, @ng-idle, jwt-decode, crypto-js, uuid; SGH packages `sgh-navbar`, `sgh-theme`.
- Commands: `ng serve --configuration=local`; `ng build --configuration=local|development|qa|production`; `ng test`; `ng lint`. Environments swap `src/environments/environment.{ts,dev,qa,prod}.ts`. CI: `bitbucket-pipelines.yml`.
- Layout under `src/app/`: `auth/` (guards, AuthService, AuthorizationService), `interceptor/`, `services/` (~45 feature services), `models/` (DTOs per feature), `constants/`, `util/`, `pipes/`, `directives/`, `common/`, `inner/` (protected UI; `inner/ocr/<feature>/`), `outer/` (login, OAuth callback, logout).

## 2. Routes and screens (under `/inner`, each guarded by `AuthorizationGuard` + `data.feature`)

| Route | Feature | Screen |
|---|---|---|
| `dashboard` | VIEW_DASHBOARD | Charts and counts |
| `ocr/file-upload` | F00002 | PDF upload + status list |
| `ocr/ocr-results` | F00003 | Transactions (assign, escalate, batch) |
| `ocr/batch-management` | F00004 | Batches (approve, reject) |
| `ocr/batch-management/rejected-transactions` | F00011 | Rework and manual posting |
| `ocr/documents` | F00005 | Processed visits (validation modal) |
| `ocr/master-files-setup/tracker-addresses` (+ `/requests` F00129) | F00006 | Tracker addresses and approval requests |
| `ocr/master-files-setup/adjustment-codes-master-file` | F00009 | Adjustment code discovery |
| `ocr/master-files-setup/escalation-keyword-mapping-master-file` | F00010 | Escalation keyword mapping |
| `ocr/keyword-search` | F00007 | Keyword search requests |
| `ocr/audit-logs/visit-changelogs` | VIEW_VISIT_LEVEL_CHANGELOGS | Audit logs |
| `ocr/escalations` | F00188 | Escalations |
| `ocr/file-exports` | F00012 | Exports |
| `eob-conversions/file-upload` | F00203 | EOB → 835 conversion upload |
| `admin-controls/{client,feature,role}-management` | VIEW_APPLICATION_CONTROLS / CONFIGURE_* | Admin and RBAC |
| `no-privileges`, popup PDF views | — | Utility |

Functional screens: upload (multipart to S3) → scrubbing (mark blank pages) → validation modal (visits, AI suggestions, reason/remark codes, write-offs, page groups) → assignment → posting categories → batches → rejected rework.

## 3. Backend integration
- Base URL `environment.apiUrl` (local `http://localhost:8000`; prod ml-prod-ocr-api host). A hardcoded dev URL sits in `pdf-status-details.service.ts`.
- Auth: SGH OAuth2 + PKCE; tokens in sessionStorage. Interceptors (in `app.module.ts`): `AuthInterceptor` (401 refresh/retry), `HttpRequestInterceptor` (Bearer; listed **twice**, check), `ContextHeadersInterceptor` (`X-Timezone`, `X-Initial-Load`), `LoadingInterceptor` (global spinner), `HttpErrorInterceptor` (SweetAlert; 600 s timeout, 300 s blobs). `BYPASS_INTERCEPTORS` is used for S3 presigned PUTs.
- Guards: `AuthGuard`, `AlreadyLoggedInGuard`, `HomeRedirectGuard`, `AuthorizationGuard`.
- All paths are snake_case on `apiUrl`, and most calls pass `license_key`.

### Endpoints by service

| Service | Calls |
|---|---|
| authorization | GET `/license_keys_for_roles`, `/get_auth_features/` |
| client-properties | GET `/get_client_properties` |
| upload-file / multipart-upload | GET `/get_if_filename_exists`; POST `/upload/start`, `/upload/part-urls`, PUT presigned S3, POST `/upload/complete` |
| pdf-status-details | GET `/get_pdf_status_by_license_and_filters`, `/get_unblank_pdf_availability`, `/get_pages_by_sheet`; PUT `/update_status_and_uploaded_by`; POST `/update_scrubbing_blank_page`, `/complete_scrubbing` |
| transactions | GET `/filter_transactions`, `/transactions_by_auto_id`, `/get_posting_ctgs`, `/get_keywords_list`; POST `/get_assigned_count`, `/assign_transactions`, `/update_posting_ctgs_trx`, `/mark_trx_as_escalated` |
| batch-management | GET `/batch_details_filter`, `/open_batch_exists`, `/get_records_of_the_batch`; POST `/create_new_batch`, `/add_record_to_batch`, `/submit_batch`, `/bulk_batches_approve`, `/reject_transactions_from_batch`, `/remove_transactions_from_batch` |
| rejected-transactions | GET `/filter_rejected_transactions`, `/get_rework_visit_scoped_info`, `/get_visit_history`; PUT `/update_rework_visit_scoped_info`; POST `/mark_trxs_manually_posted` |
| processed-visits-details | lookup `/get_processed_visits_by_filters`, `/record_by_primary_key`; validation `/validate_record`, `/save_validation`; codes `/update_reason_code`, `/remark_codes_for_document`, `/update_remark_codes`; visit data `/get_visits_for_transaction`, `/get_icn_for_visit`, `/update_icn_for_visit`, `/get_adj_codes_for_visit`, `/update_adj_codes_for_visit`, `/get_other_info_for_visit`, `/update_other_info_for_visit`; page state `/update_blank_page`, `/update_reviewed_page`, `/update_not_in_amd`; stamps `/get_stamp_option_list`, `/update_stamp_option`; escalation params `/get_esc_params_for_visit`, `/update_esc_params_for_visit`, `/update_escalation_params`; visit scope `/get_visit_scoped_info`, `/update_visit_scoped_info`; page groups `/update_page_group_status`, `/get_page_groups_for_trx`, `/page_group_reopen_conditions`, `/reopen_page_group`; `/get_write_off_code_list` |
| processed-visits-download | POST `/download-csv` |
| escalations | GET `/get_escalation_records`; POST `/mark_records_as_escalated`, `/export_escalations` |
| escalation-keyword-mapping | GET `/get_esc_phrase_mappings`, `/get_esc_params_values`; POST `/update_esc_phrase_mapping`, `/update_esc_phrase_mapping_status`; DELETE `/delete_esc_phrase_mapping` |
| file-exports / keyword-search | GET `/get_file_exports`; GET `/filter_keyword_search_requests`, POST `/create_keyword_search_request` |
| tracker-addresses / requests | GET `/tracker_address_filter`, `/get_tracker_requests`, `/get_tracker_request_info`, `/get_pending_request_count`; POST `/insert_tracker_address`, `/approve_tracker_request`, `/reject_tracker_request`, `/request_tracker_update`; PUT `/update_tracker_address` |
| adj-code-discovery / standard codes | GET `/get_adj_code_mappings`, `/get_reason_codes_list`, `/get_remark_codes_list`; POST `/update_adj_code_mapping` |
| dashboard | GET `/carrier_count`, `/last_ocr_date`, `/last_file_upload_date`, `/last_6month_pdf_details`, `/last_3month_total_uploaded_pdf_count`, `/last_3month_weekly_pdf_status`, `/last_3month_weekly_address_match_count`, `/daily_converted_summaries`, `/get_eob_stats` |
| eob-conversions | GET `/get_eob_records`, `/is_eob_exist`; POST `/create_eob_upload_metadata`; PUT `/transfer_x12_835`, `/update_eob_file_status` |
| visit-changelogs | GET `/filter_visit_changelogs` |
| admin | clients `/get_filtered_clients`, `/get_filtered_accounts`, `/create_client`, `/create_account`, `/update_client`, `/update_account`; features `/get_features`, `/get_feature_tree`, `/create_feature`, `/update_feature`; roles `/get_filtered_roles`, `/get_privilege_mapping`, `/create_role`, `/update_role`; remote storage `/get_remote_storage_configs`, `/create_/update_/delete_remote_storage_config`; `/get_usernames_by_client` |
| code-list-upload | POST `/${endpoint}` (dynamic multipart) |

## 4. State management
No NgRx. RxJS `BehaviorSubject`s in services (`AuthorizationService.activeClientContext` = client, license key, role, features); `sessionStorage` (`activeClient`, `activeSubClient`, tokens); `LocalStorageService`, `UserPreferenceService`; `@Input/@Output` and MatDialog data; `CrossWindowCommunicationService` for popup PDFs; `NavigationStateService`; `LicenseKeyInputSrcFilterManagerService`.

## 5. User flow: screen → service → endpoint
- **Upload:** `UploadNewFilesComponent` → `/get_if_filename_exists` → multipart `/upload/*` + S3 PUT → `/update_status_and_uploaded_by`; list via `/get_pdf_status_by_license_and_filters`.
- **Scrubbing:** `ScrubbingViewComponent` → `/get_pages_by_sheet`, `/update_scrubbing_blank_page`, `/complete_scrubbing`.
- **Results → assign / escalate / batch:** `TransactionsComponent` `/filter_transactions` → assignment modal `/get_assigned_count`, `/assign_transactions` → `/mark_trx_as_escalated` → `/create_new_batch`, `/add_record_to_batch`, `/submit_batch`.
- **Batches:** `/batch_details_filter` → `/bulk_batches_approve`, `/reject_transactions_from_batch` → rejected rework `/filter_rejected_transactions`, `/mark_trxs_manually_posted`.
- **Validation:** `/get_processed_visits_by_filters` → modal `/validate_record`, `/save_validation` + code/ICN/adjustment/page-group updates; CSV via `/download-csv`.
- **Escalations/exports:** `/get_escalation_records`, `/mark_records_as_escalated`, `/export_escalations` → `/get_file_exports`.
- **Admin/RBAC:** client/feature/role services; routes and navigation driven by `/get_auth_features/` + `/license_keys_for_roles`.

## 6. Conventions (from the frontend's own CLAUDE.md)
- Do **not** run `ng build/test/lint/serve` after changes.
- Banned: standalone components, signals, `@if/@for`. Use `takeUntil(destroy$)`, not `async` pipe.
- SweetAlert2 only for alerts (no MatSnackBar). Global spinner is automatic.
- Services return raw Observables; components handle errors. Backend pagination is 1-indexed.
- SCSS tokens, no `::ng-deep`, do not raise `angular.json` budgets. Material imports only in `angular-material.module.ts`.
- Models in `src/app/models/<feature>`; auth code only in `src/app/auth/`. Commits: `MLW-#### | type: message`.

## 7. Gotchas observed
- `HttpRequestInterceptor` registered twice in `app.module.ts`.
- The frontend CLAUDE.md is stale on admin (it lists F00200 / `AdminEmailGuard`, but routes use `VIEW_APPLICATION_CONTROLS` / `CONFIGURE_*`) and on uploads (it describes `AwsS3Service`, but code uses backend-presigned multipart).
- `AuthInterceptor` builds a Basic header from a client-side `clientSecret` (exposure risk); `inner.service.ts` has a leftover hardcoded sample URL; feature IDs mix `F00xxx` and named constants.
