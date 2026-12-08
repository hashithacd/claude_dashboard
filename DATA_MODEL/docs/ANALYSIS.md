# Data Analysis — guardrails, ETL, query catalog, findings

> Living document, updated by `/run-analysis`. Owner agent: `data-analyst` (skill `data-analysis`). Source DB: [DATABASE.md](DATABASE.md). Source: MySQL via guarded ETL. Refresh: `/run-analysis`, `etl.py --run-all`. Last updated: 2026-10-13.

## 1. Approach
Growing, prompt-driven analysis for real-time decision making. Only the reports requested are built; each one becomes a saved, optimized query in `analysis/queries/`. Results that will be reused are loaded into local Parquet so repeat questions never touch MySQL.

```
 saved query (.sql) ──► run_query.py / etl.py ──guardrails──► MySQL READER (read-only)
                                                   │
                              incremental upsert   ▼
                         analysis/data/<dataset>.parquet  ──► pandas ──► findings (this file)
                         analysis/data/_manifest.json            analysis/query_log.jsonl (audit)
```

## 2. Guardrails (enforced in `run_query.py`, reused by `etl.py`)

| # | Guardrail | Why |
|---|---|---|
| 1 | Reader endpoint only (`MYSQL_READER_HOST`); session `READ ONLY` | No load on writer, no writes possible |
| 2 | One statement, must start with `SELECT`/`WITH`; `INSERT/UPDATE/DELETE/DDL/CALL/SET/LOCK/INTO/SLEEP…` blocked | Read-only by construction |
| 3 | Only schemas from the env file; `information_schema/mysql/sys/performance_schema` blocked | Scope control |
| 4 | PHI/PII columns denied by name (patient names, `dob`, `member_id`, `patient_id`, `subscriber_id`, `ocr_string`, addresses, `icn`, `check_number`, `visit_number`, request/response objects, …); **exception:** `visit_number` may appear only inside `JOIN ... ON` (join key), never in SELECT/WHERE/GROUP BY/ORDER BY, and only that column | Healthcare data protection |
| 5 | Aggregate-only (`GROUP BY` or `COUNT/SUM/AVG/MIN/MAX`) | No row dumps |
| 6 | `EXPLAIN` pre-check; blocked above 20M estimated scanned rows | Protects production from heavy scans |
| 7 | Server-side timeout 120 s (`max_execution_time`); 1000-row result cap | Bounded cost |
| 8 | Audit log `analysis/query_log.jsonl` (name, params, hash, rows, seconds, est. scan; no results) | Traceability |

Verified by `python .claude/skills/data-analysis/scripts/test_guardrails.py` (15 blocked + 3 allowed cases, run after any guardrail change) and earlier by hand: `DELETE`, PHI column, `SELECT *`, `information_schema`, multi-statement/`DROP`, and `INTO OUTFILE` were all blocked.

## 3. ETL → Parquet (`etl.py`)
- **Extract:** same guarded aggregate query, window by `from_date`/`to_date`. Datasets are declared in `analysis/datasets.json` (query, keys, date column, backfill days, `rates`, `sum_across`).
- **Window policy:** every dataset keeps the **last 3 months** (`backfill_days: 92` in `analysis/datasets.json`: initial backfill and the window used when a schema change forces a rebuild). Older days already in Parquet are kept by the incremental upsert. A window longer than the data allows is harmless. The LLM dataset now also spans the full 3 months (2026-07-03 → today) because it joins through the batch transactions rather than `current_batch_id`.
- **Incremental:** first run backfills `--days`; later runs re-pull only the last `--refresh-days` (default 2, to catch late updates) and **upsert by key**. Older days are never re-scanned (`ocr_mf_pdf_pages.convertedDate` is unindexed, so each scan reads the whole 3.3M-row table).
- **Load:** `analysis/data/<dataset>.parquet` (zstd) + `_manifest.json` (rows, date range, last run, query hash). `SUM()` Decimals are cast to numbers.
- **Never writes to the database.** Parquet and CSV outputs are git-ignored (business data).
- **Schema evolution:** if a query gains or loses columns, the next `--run` detects it and rebuilds the whole window once (no manual `--full`), so extending a query never leaves mixed-schema files.
- **Two client sets (2026-10-13):** saved queries take a `{schema}` param. `analysis/datasets.json` registers each dataset for HTRX (`sgh-ocr-correspondence-htrx`) and as `<dataset>_other` (`extends` the base entry, `params.schema` = `sgh-ocr-correspondence`, own Parquet). The OTHER schema must be added to `config/env.prod` as a `DATABASE_*` key (guardrail allow-list); column parity with HTRX is *unverified* until the first OTHER run.
- **Rollups:** `etl.py --rollup` derives any coarser level from the single finest-grain file.
- Commands: see [skill](../.claude/skills/data-analysis/SKILL.md). Inspect without DB: `etl.py --list`, `--show <dataset>`.

## 3b. Standing rules for every analysis (same commands, every time)
**Extend before you add:** if a new report is a coarser level or an extra metric of an existing dataset, extend that dataset's query (add columns) or use `--rollup`; create a new query/Parquet only for a genuinely different grain or source. Each report then needs exactly these artifacts:
1. **Parametrized query** `analysis/queries/<name>.sql` (standard header; additive counts at day grain, finest useful grain).
2. **Registry entry** in `analysis/datasets.json` (query, keys, date column, backfill days, optional standalone report).
3. **Parquet** via `python .claude/skills/data-analysis/scripts/etl.py --run <dataset>` (incremental). `--list` shows status; `--run-all` refreshes everything.
4. **Standalone runnable SQL** `analysis/reports/<name>.sql`: no `{params}`, literal editable dates, header explaining rules; pasteable into any MySQL client on the reader endpoint.
5. **Docs**: catalog row, definitions (below) and findings here.

**Display rule (all drill-downs, dashboard and SQL reports):** list a carrier / reason-code combination only if it has **more than 20 posted visits** (`MIN_COMBO_VISITS = 20` in `dashboard/lib.py`; `posted_visits > 20` in the SQL report), because a rate on a tiny sample misleads (1 of 1 = 100%). Views must offer a switch to show all combinations, say how many of how many are shown, and sort by success rate (default high → low). Totals, KPIs and Parquet always include every visit; the rule only hides rows in drill-down tables and charts. Change the threshold in one place and update this line.

**Dashboard rule:** the landing view of each tab (filters, KPIs, charts) must fit the viewport without scrolling at any screen resolution (chart height derived from the browser height, see [DASHBOARD.md](DASHBOARD.md)); detail goes below the fold.

Standing analysis rules: exclude test files (`LOWER(file_name) NOT LIKE '%test%'`); compute rates from summed counts, never average rates; always state the definition, date range and coverage caveats; success/failure metrics must define both sides and break failures into reasons; do only what was prompted.

## 3c. Business definitions
| Term | Definition |
|---|---|
| File executed on day D | Distinct `(license_key, file_name)` with ≥1 page whose `convertedDate` is on D |
| Posted visit | Validated visit (`ocr_mf_page_visits.is_validated=1`) behind a transaction of a batch with `ocr_mf_batch_current_status.current_batch_status='POSTED'`, reached through `ocr_mf_batch_transaction` (`transaction_id = ocr_mf_transaction_summary.auto_id`) and the summary row's (file, page, visit number). Posting day = batch `pms_posted_date`. **Counting rule:** a visit counts in the batch of its transaction only if its `current_batch_id` is empty or that same batch, so nothing is counted twice. (`ocr_mf_pdf_pages.posting_status` is `pending` on every row and `current_batch_id` is empty for most visits before Aug 2026, so neither can define it.) |
| LLM success | Final `reason_code` is a real code (not `-`) and equals `llm_identified_reason_code`; a multi-code truth (e.g. `CO234,CO16`) counts as full success if the LLM code is any one of its codes (`FIND_IN_SET`) |
| LLM failed | Any other posted visit: `llm_no_code` (LLM returned `-`/blank) or `llm_different_code` (LLM code ≠ final) |
| LLM-proposed visit | `default_record=1`. Rows with `default_record=0` are visits added later by users; the LLM has no code for them (`-`) |

## 4. Query catalog (one query = one dataset = one Parquet file; coarser levels are rollups)

| Query (`analysis/queries/`) | Dataset (Parquet) | Grain / keys | Covers | Perf |
|---|---|---|---|---|
| `daily_conversion_summary.sql` | `daily_conversion_summary` | client x converted day (`license_key,converted_date`) | Files executed, pages converted/assigned/reviewed/blank, validated visits, distinct assignee/assigner/users. All-client daily files = rollup by `converted_date` | pages scanned once + visits join, ~12 s for the 3-month backfill, 248 rows (2026-07-02 → 2026-10-01) |
| `llm_reason_code_success_daily.sql` | `llm_reason_code_success_daily` | client x posted day x carrier x true reason code (`license_key,posted_date,carrier_code,reason_code`) | LLM success at every level: total, client, carrier, reason (recall). Joins batch → batch transaction → transaction summary → visit | ~300K batch transactions drive the join (keyed lookups, no 2.9M-row scan), ~7 s for the 3-month backfill, 27.6K rows (122 KB) |
| `validated_visits_daily.sql` | `validated_visits_daily` | client x converted day x deposit date x PMS update status x validation type x batch status (`license_key,converted_date,deposit_date,pms_update_status,validation_type,batch_status`) | Validated visits (`ocr_mf_transaction_summary`, `is_validated = 1`, one row = visit x page group; test files excluded). Aggregate-only version of `SELECT omts.* ... WHERE is_validated = 1`. Window is on `convertedDate`, so a visit converted before the window but deposited inside it is not loaded. `validation_type` comes from `ocr_mf_page_visits` (LEFT JOIN via `ocr_mf_pdf_pages` on its unique key, joined on `visit_number` as a JOIN key only, restricted to `is_validated = 1` because a page can hold several visit rows with the same number and an unrestricted join duplicated 4.7% / 7.5% of rows; totals verified equal to the plain summary count). Values: `LLM_AUTOMATION`, `MANUAL`, `UNKNOWN` (no validated visit row matched, about 3% of HTRX). `batch_status` = `In batch` when `current_batch_id` is set (non-empty), else `Not in batch` (HTRX 115,380 / 14,294; OTHER 3,772 / 434; almost all UNKNOWN-type rows are not in a batch). Both schemas (`_other` = `sgh-ocr-correspondence`). Foundation for the posting analysis (status breakdown comes next). |
| `kpi_visits_daily.sql` | `kpi_visits_daily` | client x converted day x validation type x actual-LLM confirmation x posting type (`license_key,converted_date,validation_type,llm_confirmed,posting_type`) | KPI funnel inputs following the data-owner rules in `.claude/skills/kpi-funnel/SKILL.md`: validated summary rows with validation type, LLM confirmation (`llm_validation_confirmation = 1` and `llm_validated_visit = visit_number`), batch membership (`ocr_mf_page_visits.current_batch_id`) and `batch_type` AUTO / MANUAL. Batch fields are only populated from 2026-09-01. Both schemas. |
| `autobatch_blockers.sql`, `llm_visit_user_edits.sql` | none (ad hoc, CSV in `analysis/results/`; report `analysis/autobatch_blockers_report.py`) | client x placement x gate flags x edit count | section 5.7: why LLM-validated visits miss AUTO batches | ~0.6M rows scanned, seconds |
| `llm_edit_funnel.sql` | `llm_edit_funnel`, `llm_edit_funnel_other` | client x converted day x deposit date x placement x posted x edits x reason kept x gate gap ... | Auto batch outcomes page, LLM validated -> person edited -> posted (sections 5.7, 5.9, 5.10) | ~0.6M rows scanned, ~30 s |

**Standalone report (`analysis/reports/`, run directly in any MySQL client):**
- `llm_reason_code_success_drilldown.sql`: ALL CLIENTS / CLIENT / CARRIER / REASON in one result from a single pass (`GROUP BY ... WITH ROLLUP`). `level_name` filters the level; per client the CLIENT row is first, then carriers (largest first) with their reason codes underneath, ALL CLIENTS last. Editable: the posting-date window and the `posted_visits > 20` display-rule filter (392 rows with the rule: 175 carriers, 212 carrier × reason combinations).

**Reading any level from Parquet (no DB):** `etl.py --rollup <dataset> --by <cols> [--since D] [--until D] [--sort col] [--top N]`, e.g. `--rollup llm_reason_code_success_daily --by license_key,carrier_code`. Rates are recomputed from summed counts; distinct counts that are not additive at that level are omitted automatically (registry `sum_across`).

**Consolidation history (2026-10-01):** earlier drafts had separate client-level and carrier-level LLM queries/files and a separate `files_executed_daily`. They were merged into the two above because the finest-grain dataset contains the coarser ones. Cross-check after merging: LLM totals 30,867 / 21,007 / 68.06% and the daily file counts (20, 26, 15, 30, 12, 33, 9, 38, 26, 17, 17) are identical to the pre-merge results.

**Optimization of the supplied example:** the original used schema `sgh-ocr-correspondence` and read `ocr_mf_pdf_pages` five times (four CTEs plus a UNION). The saved version targets `sgh-ocr-correspondence-htrx`, scans pages once into a CTE, joins visits only for window pages, and builds unique users from that CTE; it replaces `ROW_NUMBER() <= 5` by an explicit date window and adds `files_executed`. Metrics and the test-file filter are unchanged.

## 5. Findings

### 5.1 Files executed per day (`--rollup daily_conversion_summary --by converted_date`) — 2026-09-17 → 2026-10-01 (11 active days; no rows on weekends)

| Date | Files | Pages | Active clients |
|---|---:|---:|---:|
| 2026-10-01 (Thu) | 20 | 12,061 | 4 |
| 2026-09-30 (Wed) | 26 | 16,709 | 4 |
| 2026-09-29 (Tue) | 15 | 5,396 | 4 |
| 2026-09-28 (Mon) | 30 | 22,973 | 4 |
| 2026-09-25 (Fri) | 12 | 6,098 | 4 |
| 2026-09-24 (Thu) | 33 | 20,268 | 3 |
| 2026-09-23 (Wed) | 9 | 2,461 | 4 |
| 2026-09-22 (Tue) | 38 | 17,877 | 4 |
| 2026-09-21 (Mon) | 26 | 17,723 | 4 |
| 2026-09-18 (Fri) | 17 | 2,840 | 4 |
| 2026-09-17 (Thu) | 17 | 11,059 | 4 |
| **Total** | **243** | **135,465** | |

- Average 22.1 files per active day (median 20); range 9–38. Pages per file vary a lot (about 165 to 770 pages per file by day), so file count alone does not track workload; pages is the better load measure.
- Today (2026-10-01) is a partial day; it was already at 20 files / 12,061 pages when queried.

### 5.1b Three-month context (2026-07-02 → 2026-10-01)

| Month | Files | Pages | Active days | Files / active day |
|---|---:|---:|---:|---:|
| 2026-07 | 613 | 412,480 | 22 | 27.9 |
| 2026-08 | 568 | 375,839 | 21 | 27.0 |
| 2026-09 | 454 | 254,086 | 21 | 21.6 |
| 2026-10 (1 day) | 20 | 12,061 | 1 | 20.0 |
| **Total** | **1,655** | **1,054,466** | 65 | 25.5 |

- Daily file volume fell from about 28 per active day in July to about 22 in September, and September pages are 38% below July (254,086 vs 412,480), so the 15-day window in 5.1 is the quieter part of the quarter.
- The only weekday with no data is 2026-09-07 (a US holiday, *inferred*). The sections 5.1 and 5.2 below are 15-day snapshots from 2026-09-17.

### 5.2 15-day execution summary by client (same period)

| license_key | Pages | Validated visits | Visits per 100 pages | Assigned % | Reviewed % |
|---|---:|---:|---:|---:|---:|
| 162661 | 104,640 | 13,888 | 13.3 | 98.3 | 34.3 |
| 163142 | 4,870 | 691 | 14.2 | 100.0 | 44.2 |
| 163144 | 2,652 | 471 | 17.8 | 95.3 | 24.7 |
| 163145 | 23,303 | 3,520 | 15.1 | 92.6 | 24.0 |

- Client 162661 carries about 77% of all pages (104,640 of 135,465); 163145 is second at 17%.
- Assignment is nearly complete (93–100%), but only 24–44% of converted pages are marked reviewed, so review is the backlog stage.
- `blank_page_count` is 0 for every day and client. Likely cause: blank pages are removed during scrubbing before they are counted (*unverified*); do not read it as "no blank pages".
- `reviewed_page` counts include recent days still in progress; treat the latest 2–3 days as incomplete.

### 5.3 LLM-identified reason code success on posted visits (posted 2026-07-03 → 2026-10-02, 3 months)

| license_key | Posted visits | LLM success | LLM failed | Success % | Failed: no LLM code | Failed: different code | Success % (LLM-proposed visits only) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 162661 | 95,456 | 62,759 | 32,697 | 65.75 | 21,159 | 11,538 | 84.2 |
| 163145 | 18,773 | 12,232 | 6,541 | 65.16 | 4,402 | 2,139 | 85.1 |
| 163142 | 9,019 | 5,814 | 3,205 | 64.46 | 1,719 | 1,486 | 79.6 |
| 163144 | 3,722 | 2,939 | 783 | 78.96 | 469 | 314 | 90.3 |
| **All** | **126,970** | **83,744** | **43,226** | **65.96** | **27,749** | **15,477** | **84.2** |

| Month (posting date) | Posted visits | Success % | Success % (LLM-proposed) | No LLM code % |
|---|---:|---:|---:|---:|
| 2026-07 (from 07-03) | 43,873 | 70.3 | 90.9 | 22.6 |
| 2026-08 | 43,334 | 58.1 | 75.5 | 23.1 |
| 2026-09 | 36,451 | 70.5 | 87.0 | 19.0 |
| 2026-10 (2 days) | 3,312 | 61.1 | 77.1 | 28.0 |

- Headline success is **66.0%** per the stated definition, **84.2%** counting only visits the LLM proposed. 64% of failures (27,749 of 43,226) are visits where the LLM returned no code (`-`), almost all of them visits added later by users (about 27,500 non-proposed visits), so which of the two rates is the right KPI is a business decision. The query reports both.
- **August dip (58.1%)** is driven by `DOR`: 5,996 of August's failed visits have `DOR` as the true code, against 1,374 in September. Why the DOR volume moved is unknown (*unverified*).
- Weekly success ran between 54% and 74% (low in late Aug / early Sep, about 70% to 72% in the most recent weeks; first and last weeks are partial).
- **Definition change (2026-10-02):** the first version counted visits through `ocr_mf_page_visits.current_batch_id`, which is empty for 2,790 visits in posted batches (and for almost everything before August). The definition now goes through the batch transactions (see 3c). On the earlier window (Sept 8 → Oct 1) it moves 30,867 visits / 68.06% to 33,657 / 70.4%; the added visits are almost all successes. Figures reported before 2026-10-02 are slightly low and superseded by the table above.
- **Coverage:** not every posted transaction can be tied to a visit (about 7% in the September check: 35,047 of 37,859), so posted visits are a lower bound. A visit that was posted twice is counted in the batch it currently belongs to, or in the earliest-recorded batch if it has none (*inferred*).
- **Posted-visit rule (changed 2026-10-27, KPI funnel is authoritative):** a visit counts only if `page_visits.current_batch_id` is not null and equals its POSTED batch; the dataset is now dated by the two KPI dates (converted date and deposit date, switched globally in the dashboard) instead of the batch posted date, and only visits converted from 2026-09-01 are shown. Re-measured 2026-10-27 (converted basis, 09-01 onward): 51,501 posted visits, 65.4% AI success, against 51,543 posted visits in the KPI funnel (gap 0.08%). The earlier rule also counted visits with an empty `current_batch_id` (Jun to Aug history), so all figures below that predate this change are higher in volume and not comparable. The Parquet must be re-pulled (`etl.py --run llm_reason_code_success_daily --full`, and `_other`).
- **Matching (changed 2026-10-27):** exact equality for single codes; a multi-code truth is matched if the LLM's single code is any of its codes (`FIND_IN_SET`, full credit, so slightly lenient). Code order is irrelevant: `rollup.py` merges `CO234,CO16` and `CO16,CO234` into `CO16,CO234`. No spaces or lower case occur in the data (checked). `REPLACE()` is blocked by the guardrails, so spaces are not stripped in SQL. Figures in this section predate the change and the window has since moved; re-measured on 2026-07-28..10-27: 114,536 visits, 64.54% success; multi-code truths 1,413 visits, 65.7% matched (141 raw strings merge into 111 combinations, max 3 codes).

### 5.4 Drill-down: client → carrier code → true reason code (same 3 months)
Ground truth = the posted visit's final `reason_code`; carrier = `ocr_mf_page_visits.carrier_code_list` (single-valued, never blank on posted visits). Reason-level success is the LLM's recall for that true code. The Parquet reconciles exactly to the standalone report (126,970 visits / 83,744 successes). There are 1,549 carrier codes and 250 true reason codes; 443 carriers pass the display rule (more than 20 posted visits); the standalone report has 1,208 rows under that rule (497 carrier, 706 reason).

**Largest carriers (all clients)**

| Carrier | Posted visits | Share | Success % | No LLM code | Wrong code |
|---|---:|---:|---:|---:|---:|
| UHC_UHC | 33,776 | 26.6% | 62.1 | 5,237 | 7,580 |
| UHC_MAV | 4,391 | 3.5% | 82.5 | 469 | 300 |
| SUNSH_MC | 4,341 | 3.4% | 80.9 | 800 | 27 |
| BCTX_BLC | 4,172 | 3.3% | 80.6 | 577 | 232 |
| AET_CM | 2,500 | 2.0% | 93.8 | 121 | 34 |
| BCCA_PPO | 2,475 | 1.9% | 51.4 | 1,072 | 131 |
| MDTX_FFS | 2,351 | 1.9% | 32.4 | 516 | 1,074 |
| UOHMD_GN | 2,245 | 1.8% | 83.8 | 354 | 9 |

- Weakest carriers with ≥500 visits: BNOJV_GN 2.0%, MFLM_GN 8.2%, PREMD_GN 10.5%, MLMS_MD 17.0% (all mostly "no LLM code"), and MDTX_FFS 32.4% (mostly wrong code: 1,074).
- UHC_UHC (a quarter of volume) by true reason code: `CO252` 93.0%, `CO16` 83.8%, `CO193` 90.1%, but `DOR` only 3.4% (7,737 visits) and `CO226` 0.3% (790). `DOR` is the single largest drag.

**Structural limits (not LLM quality, *inferred*):**
- **`DOR` truth (8,373 visits, 6.6%):** success 5.2% (433 matched; 5,935 got a different code, 2,005 no code). `DOR` looks like a non-standard/internal code the LLM does not produce (*unverified*; confirm its meaning with the business).
- **Multi-code truth (e.g. `CO234,CO16`):** the LLM outputs a single code, so these could never match under the old exact rule (926 visits, 0 matched). Since 2026-10-27 any one matching code counts as full success, and order is normalised (see 5.3). The dashboard notes this on the Definitions page.
- Excluding those two groups, success would be 70.8% (83,311 of 117,671). The headline definition is unchanged; this is context only.

### 5.5 Why auto posting is only about 3.5% (HTRX, converted from 2026-09-01, checked 2026-10-27)
- **Rule in production:** auto-batching takes a validated visit only if its (reason code, carrier) combination is at or above 90% in `ocr_mf_llm_combination_success_stats` (weekly, 30-day window, no-code counted as a miss, no minimum volume) and the visit has an ICN, no assignee, is not escalated and is not yet in a batch. It runs once per file after blank-page removal (SQS).
- **Eligible but not auto (week-43 stats):** 11,545 posted visits sit in eligible combinations (22.4%); 1,436 went AUTO, 10,109 did not.
- **ICN is not the cause:** 10,108 of those 10,109 have an ICN. **Escalation is not the cause:** 74. **Assignee differs:** 1,433 of 1,436 AUTO visits are assigned to the system user, whereas 8,294 of the 10,109 non-AUTO visits are assigned to a human user (1,815 to the system user). All were assigned after validation, so whether the human assignment preceded the auto run (cause) or followed it (consequence of not being auto-batched) is *unverified*.
- **Timing:** AUTO visits per converted week: W37 200, W39 468, W40 1,100, W41-W42 about 13, W43-W44 393 waiting in PENDING_APPROVAL. The auto path ran in bursts.

### 5.6 Rejections from AUTO batches (HTRX, visits converted from 2026-09-01, checked 2026-10-27)
Source: `ocr_mf_batch_transaction` (row status `REJECTED`) x `ocr_mf_batch_current_status.batch_type = 'AUTO'` x `ocr_mf_transaction_summary.rejection_reason` (the comment lives here; `ocr_mf_rejected_transaction_summary.rejection_reason` is empty and holds rework rows). Raw results: `analysis/results/reject_fate_*.csv`, `auto_rows_*.csv`, `auto_reasons_*.csv`.
- AUTO batches hold 13,265 visit rows: 4,693 PROCESSED (35%), 5,476 PENDING_POSTING (393 waiting approval; 5,083 in batches already POSTED), **3,096 REJECTED (23%)**. Standard batches reject 2,289 rows.
- **Fate of the 3,096 rejected AUTO rows:** 2,231 (72%) were posted in a different batch; 13 sit in another batch not yet posted; 852 (28%) are in no other batch (never re-batched: 664 in CLOSED batches, 188 in POSTED batches).
- **Comment given on only 663 of 3,096 (21%).** Main reasons (counts of 5+ only): incorrect or not-suggested remark code about 360, already posted / already worked through automation about 165, claim number errors about 40, missing info / escalation about 35.
- **Rejection share by auto-batch week:** W38 530, W39 644, W40 589, W41 182, W42 234, W43 460 (31% of that week's auto rows).
- **Silent leavers:** 3,824 rows of POSTED auto batches are still PENDING_POSTING while the visit now belongs to another batch (inferred: moved out without a REJECTED status).
- **Cross-check with the summary-table query (2026-10-27):** `ocr_mf_transaction_summary` keeps `rejection_reason` only while the visit is currently REJECTED (`current_batch_status = 'REJECTED'`); it is cleared on repost. 2,037 non-test visits are currently rejected (2,036 with a comment): 663 AUTO + 126 standard whose batch row is REJECTED, and **1,247 AUTO visits whose batch row is still PENDING_POSTING in a POSTED batch**. The first version of this analysis counted only batch-row REJECTED, so it missed those 1,247. Corrected: **4,343 rejected AUTO visits (33% of 13,265)**; 2,231 reposted elsewhere, 2,099 never re-batched (1,247 of them currently rejected), 13 in another unposted batch; 1,910 carry a comment. Reasons are therefore only visible for visits that are still rejected; reposted visits show no comment.
- **Reposted with the same information:** of the 2,231 rejected AUTO visits posted in another batch, 1,804 (81%) have no entry in `visit_audit_history_log` after the rejection time (427 were edited). *Inferred*: the log starts 2026-09-04 and only the existence of an edit is tested; standard batches show almost no edits after rejection (1 of 2,289), so the log may not capture every change, treat 81% as an upper bound.
- **What auto posting % would be (HTRX, 4 clients, 52,087 posted visits):** 9.0% as is (4,693 posted from AUTO batches), **12.5%** if the unchanged reposts had stayed auto (+1,804), 13.3% ceiling if every reposted reject counted (+2,231). The funnel's visit-tag figure is 3.5%. The 9.0% is the share of posted visits posted from AUTO batches; the remaining gap to a high rate is the eligibility and timing causes in 5.5.
- **Dashboard:** page *Auto batch outcomes* (after KPI funnel) shows these figures, the rejection-reason breakdown (keyword categories plus the top comments) and the posting % tiles, from dataset `batch_outcomes_daily[_other]` (query `analysis/queries/batch_outcomes_daily.sql`; client = batch owner `batch_current_status.license_key`, because transactions can carry another key, e.g. 162785 rows in 162661 batches).
- **Funnel undercount (finding):** the funnel tags auto by `page_visits.batch_type = 'AUTO'`, but only 1,740 of the 4,693 PROCESSED auto-batch rows still carry that tag (2,953 have a null tag). Counting auto by the batch's `batch_type` would roughly double to triple the auto posted figure. *Unverified* until the owner confirms which definition is intended.

### 5.7 Why LLM-validated visits do not reach an AUTO batch, and what people add (HTRX + OTHER, converted 2026-09-08 → 2026-11-09)
Source: queries `llm_visit_user_edits.sql` (main) and `autobatch_blockers.sql` (gate flags, converted from 2026-09-01); report `python analysis/autobatch_blockers_report.py <results csv>`; results CSVs in `analysis/results/`. Run 2026-11-09. Tests excluded. Scope: visits actually LLM validated (KPI funnel rule). Auto-batch gate = backend `AutomatedBatchCreationService.get_validated_transactions_for_auto_batch`: validated, unbatched, not escalated, ICN / reason code / carrier present, **assignee blank**; then only (carrier, reason) combinations >= 90% are batched.
Method limits: ICN is read as present/blank only. What a person changed is not readable (`data_value` is denied), so `visit_audit_history_log` gives edit EVENTS (`MANUAL` entries after the system's `INITIAL_VALIDATION`), not changed fields. The log starts 2026-09-04 (system entries 2026-09-08), hence the window.

| Bucket (each visit in one, first match) | HTRX visits | % of LLM validated | OTHER visits | % |
|---|---:|---:|---:|---:|
| 1 In an AUTO batch | 2,395 | 4.9% | 105 | 7.0% |
| 2 Missing / blocked field (ICN, reason, carrier, escalated) | 1,420 | 2.9% | 37 | 2.5% |
| 3 Fields complete, no person involved (90% rule / timing) | 5,433 | 11.2% | 12 | 0.8% |
| 4 Person assigned, no edit recorded | 9,654 | 19.9% | 375 | 24.9% |
| 5a ONE person edit, LLM reason code kept (light touch) | 22,770 | 47.0% | 611 | 40.5% |
| 5b 2+ person edits, LLM reason code kept | 1,048 | 2.2% | 30 | 2.0% |
| 5c Person edited and changed the reason code | 5,732 | 11.8% | 337 | 22.4% |
| Total LLM validated | 48,452 | | 1,507 | |

- **Missing fields are a small blocker.** Among LLM-validated visits outside an AUTO batch (HTRX): ICN missing 2.0%, carrier 0.7%, escalated 0.5%, reason 0.0%; together 3.1% (OTHER 2.6%). ICN is the main field gap (924 visits). Visits with a gap that were not batched sit mostly in "no batch" (1,242 of 1,420).
- **Assignee is mostly a consequence, not the root cause (corrected 2026-11-09 after the data owner described the flow).** Flow: OCR, LLM, 90%+ (carrier, reason) check, AUTO batch if it passes, otherwise validated and unbatched; then workload assignment gives the whole document to a user, and auto-batched visits keep the system user. So the 82% of LLM-validated visits with a person on them are mainly visits whose combination failed the 90% check (earlier finding 5.5: eligible combinations cover only about 15-23% of visits; AI no-code about 24% counts as a miss). The assignee only becomes the blocker for a visit that passes the check but is assigned before the per-file batching job runs (gate needs a blank assignee); 5.5 measured a human assignee on 82% of eligible visits that were not auto batched (race / ordering, not re-measured here).
- **Users edit once, and mostly keep the LLM's reason code.** Of 29,879 person-edited visits (LLM did the initial validation): 94.9% have exactly one edit event, 4.7% two, 0.4% three or more; reason code changed in 19.4% (OTHER 34.4%). So 5a is the "validated by the user and only a few other fields updated" group: **47.0% of LLM-validated visits (HTRX), 40.5% (OTHER)**; with 5b, 49.2% / 42.5%.
- **What the edit adds** (share with the field filled, not auto batched): payment code 0% without a person edit, 78.0% after one (OTHER 84.4%); remark codes 0% vs 51.1% (OTHER 49.1%); ICN 91.7% vs 99.7% (OTHER 89.2% vs 100%). The LLM never supplies payment code or remark (`llm_identified_remark_code` is empty on every visit). *Inferred*: payment code, status, source and check number are filled with client defaults on the manual save path (`main.py` ~l.741-768), so many one-edit visits are probably a confirm-and-save, not a typed correction. Verify with the data owner or the frontend before relying on it.
- **Does not reconcile with the 90% rule:** bucket 3 (fields complete, no person) is 11.2% of HTRX visits; these are held by the combination rule or timing, not by missing data.
- **Recommendations (to take to the backend/frontend owners; no change made here):** (1) do not assign or lock LLM-validated visits when a person only opens or saves them, or let the auto gate accept a visit whose assignee is the system or whose only edits are default-filling saves; (2) derive payment code, status, source and check number in the LLM validation path as the manual save does, so the visit is complete without a person; (3) fix the ~3% field gaps at the source, ICN first (page-level ICN extraction check), plus escalated visits; (4) review the 19% / 34% reason-code changes by carrier and reason (drill-down on the AI page) to find systematic LLM errors; (5) re-run this after (1) and (2) and compare bucket 1.
- **Caveats:** edit events are not fields (one event can change many fields); 7,011 HTRX LLM-validated visits have no system `INITIAL_VALIDATION` entry (earlier validation or log join gap), they stay in the buckets by their other attributes; flags are a snapshot at ETL time.

### 5.8 Sizing the process changes: eligibility rule simulation (HTRX + OTHER, weeks 2026-10-05 → 2026-11-02)
Source: `python analysis/eligibility_simulation.py HTRX|OTHER` on dataset `llm_reason_code_success_daily[_other]` (posted visits, converted from 2026-09-01). Run 2026-11-09. For each week the (client, carrier, true reason) combinations are judged on the 30 days before it, then that week's visits are matched. Result = share of posted visits that WOULD be batched with the AI's correct code (upper bound: ignores the assignment race, ICN gaps, escalation and timing). "Wrong" = visits in an eligible combination where the AI gave a different code (would be auto posted with a wrong code).
| Rule | HTRX correct | HTRX wrong | OTHER correct | OTHER wrong |
|---|---:|---:|---:|---:|
| A today: no-code = miss, no min volume | 16.8% | 0.2% | 9.6% | 0.2% |
| B no-code excluded from accuracy | 49.1% | 1.3% | 32.6% | 0.7% |
| C = B + min 5 coded visits | 42.2% | 0.9% | 14.3% | 0.2% |
| D = B + min 10 coded visits | 38.6% | 0.8% | 8.5% | 0.2% |
- Rule A's 16.8% (HTRX) against a measured batch-based auto share of about 9.0% means roughly 54% of eligible visits are really batched; the remaining ~46% are lost to the assignment race, ICN gaps, escalation and timing (estimate, not decomposed). Applying that realisation to rule C gives about 23% (HTRX), an estimate.
- Wrong-code risk is small: 2.2% of batched visits under C (HTRX), 1.4% today. Keyed on the true reason (proxy: the AI's wrong code would route the visit to another combination).
- A minimum volume matters mostly for OTHER (tiny volumes: 827 posted visits in the period, so rules C and D cut eligibility sharply).
- Not simulated (no data): daily vs weekly refresh, 90d + 30d dual window, fix-in-place, pre-batch checks.

### 5.9 LLM validated -> user edited -> posted, and what the edits contain (HTRX + OTHER, converted 2026-09-08 → 2026-11-09)
Source: query `llm_visit_edit_breakdown.sql`, report `python analysis/llm_edit_funnel_report.py <csv>`, run 2026-11-09. Scope: actually-LLM-validated visits; posted = visit's batch is POSTED. "Edited" = at least one `MANUAL` entry in `visit_audit_history_log`; field-level changes are NOT readable (`data_value` denied), so the breakdown uses the state at the end plus event counts.
| Step (HTRX) | Visits | Share |
|---|---:|---:|
| LLM validated | 48,452 | |
| of which posted | 42,215 | 87.1% |
| posted with an audit trail | 36,758 | |
| posted exactly as the LLM validated (no person edit, reason = LLM) | 7,774 | 21.1% |
| person edited, then posted | 28,984 | 78.9% |
| not classifiable (posted, no audit entries) | 5,457 | |
Edited-and-posted, exclusive: reason code changed 19.1%; escalated at some point 6.0%; remark code added 38.8%; re-validated (2+ edits) 0.6%; one save with nothing else detectable 35.6% (this label was wrong, see 5.10: field-level data shows which fields changed). Not exclusive: payment code present 77.6%, remark present 51.0%, ICN present 100%, 2+ edit events 5.0%, system re-validation 0%.
OTHER: 1,104 posted with trail, 14.9% as LLM, 85.1% edited; reason changed 34.6%, remark added 38.4%, one save 25.9%, escalated 0%.
- **ICN is a posting prerequisite:** 100% of posted visits have an ICN, against 14.8% of unposted LLM-validated visits with none (OTHER 10.7%). Whether the person typed it cannot be seen; the ICN-missing share among unedited visits suggests it is the real hard gap.
- **Escalation:** 8.3% of unposted LLM-validated visits are escalated now; 9.5% of edited-posted visits were escalated at some point (HTRX; none in OTHER).
- **Caveat:** the 5,457 posted HTRX visits without audit entries are excluded from the shares above; including them would overstate "posted as the LLM validated it" (31.0%).

### 5.10 Which fields people change after the LLM validated a visit (HTRX + OTHER, converted 2026-09-08 → 2026-11-09; supersedes the guesses in 5.7 and 5.9)
Guardrail exception approved 2026-11-09: `visit_audit_history_log.data_value` may be tested for field NAMES only (values stay denied). Query `llm_visit_edit_fields.sql`, results `analysis/results/llm_visit_edit_fields_*.csv`. Log shapes (backend `visit_history_log_service.py`): `INITIAL_VALIDATION` = array of `{field_key, old_value, new_value}` written for the system (the LLM's state, only fields with a meaningful value); `MANUAL` = the changed fields. Scope: actually-LLM-validated visits with at least one person edit (HTRX 29,896; OTHER 984).
| Field changed by the person (share of edited visits) | HTRX | OTHER |
|---|---:|---:|
| payment code | 78.0% | 84.5% |
| reason / remark per CPT (`reason_remark_by_cpt`) | 65.6% | 76.4% |
| ICN | 48.0% | 43.5% |
| attention | 18.1% | 0% |
| remark description | 14.2% | 2.4% |
| time frame | 13.9% | 0% |
| insurance type / check number / payment status | under 2% | 13.2% / 4.9% / 1.1% |
- **Fields changed per edited visit:** 1 field 29.3%, 2 fields 34.3%, 3 fields 20.2%, 4+ fields 16.2% (HTRX).
- **The LLM's own log carries** ICN for 76.3% of LLM-validated visits (OTHER 77.1%), check number 85.5%, carrier 84.9%, payment status and insurance type 85.5%, and NEVER payment code or remark description (0%).
- **Single-save group, explained.** The "one save, nothing else detectable" group in 5.9 is not empty: exactly one field changed on 8,748 HTRX visits, of which payment code only 5,210 (17.4% of all edited visits, pure confirm-and-save), ICN only 1,922, CPT reason/remark only 1,593. Payment code is set by the manual save from the client's coverage mapping (backend `main.py` ~l.761) and the LLM path never sets it, so it appears on almost every edit even when the person typed nothing. Excluding it, about 83% of edited visits carry a real person change: ICN (fill or fix) and CPT-level reason / remark are the two main ones.
- **ICN:** present in the LLM's log for 76.3%, yet changed by the person on 48.0% of edits: the LLM misses an ICN on about 24% of visits and the person fills or corrects it on about half of all edited visits. This replaces the earlier "ICN is only a small gap" reading (5.7).

### 5.11 Textract check of posting fields on sample pages (first run 2026-11-09, 20 HTRX pages)
Goal: see which of the fields needed to post (`docs/DATAFLOW.md`, "Fields needed to post") AWS Textract can find on the source pages, above all the ICN the LLM misses on about 24% of visits (5.10). Tooling in `analysis/textract/`:
1. **Credentials:** placeholders `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` (optional), `AWS_REGION`, `S3_BUCKET_NAME` were appended to `config/env.prod` (`PROFILE`, the key prefix, already exists). Check with `python analysis/textract/aws_common.py`. Least privilege: `s3:GetObject` and `s3:ListBucket` on `<PROFILE>/*`, `textract:AnalyzeDocument`.
2. **Page paths from the DB:** `ocr_mf_pdf_pages` / `_converted` / `transaction_summary` `file_path` = `s3://<license_key>/ocr_splitted/<file_name>/page_<NNNNN>.pdf` (2.8M pages for 162661, all `.pdf`); S3 key = `<PROFILE>/` + that path, bucket = the main bucket (`S3_BUCKET_NAME`), as in the backend `services/s3_key_resolver.py`.
3. **Sample:** `queries/textract_sample_pages.sql` (page identifiers and 0/1 flags only; 1 page in `mod`, deterministic) through `run_query.py --save`: 663 HTRX pages for 2026-09-08 → 2026-11-09 (14 with an ICN missing in the system).
4. **Fetch:** `python analysis/textract/fetch_pages.py --limit 20` (half ICN-missing, half ICN-present) saves the PDFs in git-ignored `analysis/data/s3_pages/`.
5. **Textract:** `python analysis/textract/run_textract.py --limit 20 --yes` (FORMS + TABLES + 11 QUERIES: ICN, check / EFT, payer, date of service, charge / allowed / paid, CPT, reason, remark, claim status, plus regex token counts). Output `analysis/results/textract_fields_<ts>.csv` has presence flags, counts and confidences only. Cost is printed first (about $0.08 per page with queries at approximate list prices, verify).
- **Limits:** only fields that are printed on the page can be found (deposit date, payment code / status / source and payment method are defaults); the results cannot be compared with the system's values page by page because values are not read (guardrails), only presence and the ICN-missing split.
- **PHI:** pages go to AWS Textract; confirm the AWS account and region are covered by the BAA before running with `--yes`.

### 5.12 Current OCR + LLM setup against AWS Textract: performance and cost (2026-11-09; 20-page sample, estimates)
**Current setup (from the backend repo, partly second-hand):** local Tesseract (ocrmypdf) on EC2, then one OpenAI `gpt-4o-mini` extraction call per page, plus a fine-tuned `gpt-4o-mini` classifier for reason codes (called twice per page, a bug) and RAG (`text-embedding-3-large` + `gpt-4o`) for the ~20% low-confidence pages. The backend's own cost note (`sgh-ml-ocr-service/OCR_vs_OpenAI_Direct_Cost_Analysis.md`) puts the LLM at about **$0.0026 per page** (extraction $0.00041, RAG $0.0018). Its prices, EC2 types, volumes and the 20% RAG share are assumptions, and the LLM repos were not opened here (*unverified*). Textract is not used anywhere today.
| | Current (Tesseract + LLM) | Textract FORMS+TABLES | + QUERIES | Textract text only (DetectDocumentText) |
|---|---:|---:|---:|---:|
| Per page (list price, verify) | about $0.0026 LLM + EC2 (unknown) | $0.065 | $0.080 | about $0.0015 |
| HTRX pages per month (Jul-Oct 2026) | 228K to 412K | | | |
| Per month at that volume | about $0.6K to $1.1K + EC2 | $15K to $27K | $18K to $33K | about $0.3K to $0.6K |
- **Performance (what is measurable):** on 20 sample pages Textract queries found the ICN on 4 of the 10 pages whose visit has one in the system and 0 of 10 where none is stored; the LLM's initial log carries an ICN for 76.3% of LLM-validated visits (5.10). Different bases (page sample against all visits), so only the direction is reliable: Textract queries did not beat the current ICN extraction and added no ICN where the system has none. Textract returned no allowed amount or claim status, and its CPT / reason / remark answers did not match what the page tokens show (5.11). It does not output the per-CPT reason and remark structure posting needs (`reason_remark_by_cpt`), the carrier mapping or escalation keywords, so an LLM step stays either way.
- **Cost per ICN found (rough):** Textract queries about $0.08 / 0.4 = $0.20 per ICN found, the LLM about $0.0026 / 0.76 = $0.003 per page that yields an ICN: roughly 60 times more expensive, before EC2.
- **Verdict:** keep the current setup. Textract full analysis adds about 25 to 30 times the monthly cost for no measured gain. The one option that could pay is Textract text only as a Tesseract replacement (similar list cost); its OCR quality against Tesseract is NOT measured here.
- **Not measured:** value-level accuracy (needs the DB ICN compared with the Textract ICN; the guardrails forbid reading or matching ICN values, so this needs the data owner's approval), EC2 and Tesseract real cost, real LLM spend (`open_ai_information_extraction` tokens, with a bug storing 1-tuples at `ocr_file_processing_service.py:295-296`), and the 20% RAG share. 20 pages is too small for significance.
- **Value-level ICN comparison (2026-11-09, prepared, run by the user):** the guardrails deny matching `icn` against a value, and a change to allow it was blocked by the permission classifier, so it is not run through `run_query.py`. `python analysis/textract/make_icn_compare_sql.py` builds `analysis/data/textract_extract/compare_icn.sql` (one counts-only SELECT per sampled page: validated visits, visits with an ICN stored, exact match, match ignoring spaces and dashes; no ICN column is selected) for the user to run in their own MySQL client on the reader endpoint. Only 6 of the 20 pages gave Textract a usable ICN candidate. The file holds the Textract ICNs (PHI): local, git-ignored. Results are not recorded yet.
- **Cheap savings noticed in the current setup (backend repos, not changed):** the reason-code classifier runs twice per page (a bug); the RAG share is the largest cost line.

### 5.13 Accuracy: current LLM against AWS Textract, every posting field (HTRX, 200 sampled pages, 2026-11-09)
Source: `analysis/textract/compare_values.py` (aggregate rates only, results in `analysis/results/textract_vs_llm_*.csv` and `llm_correction_rates_*.csv`), Textract run on 200 pages (about $16, FORMS + TABLES + QUERIES), guardrail exception `icn = '<literal>'` approved 2026-11-09 (CLAUDE.md rule 2). Truth proxy = the stored value after a person validated or edited the visit; errors nobody fixed are not seen. 200 pages: 186 whose visit has an ICN stored, 14 without. One page can hold several visits.
| Posting field | Current LLM | Textract (queries, 200 pages) | Identified by neither |
|---|---|---|---|
| ICN# | carried for 76.3% of LLM-validated visits; a person changed it on 29.6% (so about 70% usable as is) | candidate on 65% of pages (query alone 52.5%); equals the stored ICN on 55.4% of the 186 pages that have one (precision 79.2% of candidates); 0 of 14 pages without a stored ICN | the pages with no stored ICN (about 7%) |
| Check/Authorization # | carried for 85.5%; rarely changed by a person (value not readable, `check_number` denied) | found on 1.5% of pages | |
| Carrier Code | carried for 84.9%; not changed by people | payer name found on 97% (a name, not the carrier code; needs the mapping) | |
| Procedure (CPT) | in the per-CPT structure | CPT answered on 22%; CPT-shaped numbers on 98.5% (not compared per value) | |
| Reason Code 1-3 | final reason code found: recall 70.5%, precision 89.6%; full set on 69.8% of pages; per-CPT structure carried for 92.8% and changed by a person on 40.5% of visits | CARC tokens (CO45, PR1 ...) on 1.5% of pages, recall 0 | pages whose codes are inferred from denial wording, not printed as a code |
| Remark Codes | never supplied (0%) | RARC tokens on 3% of pages, recall 0 of 80 pages that have a stored remark | all remarks (a person adds them, 51% of edits) |
| Allowed Amount | from the per-CPT charge (`cpts`) or AMD | allowed answered on 3.5%; billed on 30.5%, equals the stored charge on 81.7% of those 60 pages (about 25% of all pages) | |
| Deposit Date | n/a | not on the page | system / deposit record |
| Payment Code | never (0%); a person's save adds it on 48.1% of LLM-validated visits | not on the page | client / coverage default |
| Payment Status, Payment Source, Payment Method, Disbursal Method, Total Payments | status and source carried for 85.5%, never changed by people | not on the page | client defaults |
| WriteOff Code and Amount 1-3 | from the CPT write-off history, else `WOINS` and 0 | not on the page | defaults |
| Notes | built by the licence formatter | n/a | formatter |
- **Reading:** Textract adds nothing where the LLM is already good (carrier, check number, reason codes) and is weaker on ICN (55% against about 70% for the LLM by the correction proxy; the two bases differ, page match against visit-level change rate). Its only edge is the billed amount and the date of service where it answers, but the LLM log does not track either, so no like-for-like comparison exists.
- **Not identified by either approach:** remark codes, deposit date, payment code / status / source / method, write-off codes, and the ICN on the roughly 7% of pages with none stored. These need defaults, a rule, or a different source, not a better reader.
- **Caveats:** reason-code tokens are rare on these pages (1.5%), so the zero Textract recall means the codes are not printed on the page as codes (*inferred*: the system derives them from denial wording), not that Textract failed. The ICN match is exact (or without spaces and dashes). The LLM's own ICN, check number and amount values cannot be compared directly (`data_value`, `check_number` denied), so the LLM side uses a person's correction rate as the accuracy proxy.

## 6. Next reports
Added on request only. Candidates will be recorded here once prompted (nothing queued).
