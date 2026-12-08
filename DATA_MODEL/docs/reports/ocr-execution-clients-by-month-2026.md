# OCR portal execution by client and month, 2026

> Source: MySQL reader, `ocr_mf_pdf_pages` and `ocr_mf_page_visits`, schemas `sgh-ocr-correspondence-htrx` (HTRX) and `sgh-ocr-correspondence` (OTHER). Window: 2026-01-01 to 2026-10-20 (October is partial). Generated: 2026-10-20. One-time report; no code or dataset was changed. Test files excluded (`LOWER(file_name) NOT LIKE '%test%'`).

## What is counted

"Listing automation" is read as the **entire OCR workflow** (upload, OCR, extraction, review), so a client counts as using it when it has pages executed. Per client license key and month (month = page converted date, `convertedDate`):
- **Pages converted** = rows of `ocr_mf_pdf_pages`.
- **Files executed** = distinct `file_name` with at least one page converted in the month (a file converted over two months counts in both, so monthly sums are slightly above the unique file count).
- **Validated visits** = distinct validated visit rows (`ocr_mf_page_visits.is_validated = 1`) on those pages, the same definition as the dashboard Execution page.
- Clients are shown by license key; this project has no client-name table.

## Summary

| Schema | Clients | Files executed | Pages converted | Validated visits |
|---|---:|---:|---:|---:|
| HTRX | 5 | 4,264 | 3,052,439 | 318,917 |
| OTHER | 3 | 917 | 52,894 | 12,808 |

## HTRX clients (schema `sgh-ocr-correspondence-htrx`)

5 clients executed documents through the OCR portal.

### Pages converted

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 162661 | 62 | 105,549 | 301,421 | 464,706 | 399,017 | 403,017 | 358,674 | 303,934 | 195,764 | 116,264 | **2,648,408** | Jan |
| 163145 | - | 2,785 | 16,109 | 13,177 | 24,746 | 27,886 | 35,088 | 34,902 | 38,541 | 26,474 | **219,708** | Feb |
| 163142 | - | 2,492 | 14,294 | 10,840 | 14,538 | 20,712 | 27,672 | 28,196 | 12,208 | 5,512 | **136,464** | Feb |
| 163144 | - | 492 | 3,030 | 4,503 | 6,152 | 6,322 | 8,470 | 8,807 | 7,573 | 2,448 | **47,797** | Feb |
| 162051 | 62 | - | - | - | - | - | - | - | - | - | **62** | Jan |
| **All clients** | **124** | **111,318** | **334,854** | **493,226** | **444,453** | **457,937** | **429,904** | **375,839** | **254,086** | **150,698** | **3,052,439** | |

### Files executed

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 162661 | 1 | 106 | 319 | 477 | 425 | 446 | 416 | 347 | 268 | 154 | **2,959** | Jan |
| 163145 | - | 11 | 53 | 51 | 57 | 117 | 124 | 124 | 111 | 69 | **717** | Feb |
| 163144 | - | 5 | 27 | 27 | 38 | 65 | 75 | 61 | 52 | 23 | **373** | Feb |
| 163142 | - | 6 | 29 | 23 | 22 | 27 | 35 | 36 | 23 | 13 | **214** | Feb |
| 162051 | 1 | - | - | - | - | - | - | - | - | - | **1** | Jan |
| **All clients** | **2** | **128** | **428** | **578** | **542** | **655** | **650** | **568** | **454** | **259** | **4,264** | |

### Validated visits

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 162661 | - | 1,810 | 11,340 | 39,191 | 44,251 | 46,131 | 40,735 | 35,481 | 24,801 | 14,726 | **258,466** | Feb |
| 163145 | - | 113 | 833 | 1,305 | 2,781 | 5,171 | 5,971 | 6,044 | 6,383 | 4,000 | **32,601** | Feb |
| 163142 | - | 260 | 1,104 | 2,046 | 2,840 | 3,669 | 4,213 | 3,887 | 1,637 | 1,541 | **21,197** | Feb |
| 163144 | - | 16 | 279 | 406 | 600 | 1,121 | 1,539 | 1,256 | 1,042 | 390 | **6,649** | Feb |
| 162051 | 4 | - | - | - | - | - | - | - | - | - | **4** | Jan |
| **All clients** | **4** | **2,199** | **13,556** | **42,948** | **50,472** | **56,092** | **52,458** | **46,668** | **33,863** | **20,657** | **318,917** | |

## OTHER clients (schema `sgh-ocr-correspondence`)

3 clients executed documents through the OCR portal.

### Pages converted

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 154095 | 139 | 3,284 | 2,423 | 1,482 | 2,575 | 4,456 | 4,099 | 2,930 | 2,007 | 1,432 | **24,827** | Jan |
| 118504 | 1,843 | 2,253 | 1,925 | 1,401 | 2,157 | 1,365 | 1,523 | 1,416 | 1,240 | 649 | **15,772** | Jan |
| 161739 | 25 | 465 | 1,309 | 1,540 | 577 | 2,309 | 1,774 | 1,662 | 1,520 | 1,114 | **12,295** | Jan |
| **All clients** | **2,007** | **6,002** | **5,657** | **4,423** | **5,309** | **8,130** | **7,396** | **6,008** | **4,767** | **3,195** | **52,894** | |

### Files executed

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 154095 | 3 | 67 | 40 | 22 | 81 | 80 | 89 | 78 | 68 | 38 | **566** | Jan |
| 118504 | 19 | 20 | 21 | 21 | 20 | 21 | 21 | 21 | 21 | 17 | **202** | Jan |
| 161739 | 1 | 14 | 17 | 20 | 5 | 25 | 20 | 18 | 16 | 13 | **149** | Jan |
| **All clients** | **23** | **101** | **78** | **63** | **106** | **126** | **130** | **117** | **105** | **68** | **917** | |

### Validated visits

| Client (license key) | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Total | First month |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 154095 | 65 | 988 | 547 | 344 | 796 | 1,037 | 1,171 | 660 | 517 | 348 | **6,473** | Jan |
| 161739 | 6 | 123 | 371 | 493 | 192 | 552 | 599 | 418 | 462 | 334 | **3,550** | Jan |
| 118504 | 340 | 454 | 373 | 248 | 347 | 261 | 242 | 214 | 190 | 116 | **2,785** | Jan |
| **All clients** | **411** | **1,565** | **1,291** | **1,085** | **1,335** | **1,850** | **2,012** | **1,292** | **1,169** | **798** | **12,808** | |

## Caveats

- Pages data starts in mid-January 2026 (earliest converted date in `ocr_mf_pdf_pages` is 2026-01-14), so January is partial.
- Keys are listed under the schema where they have data; I did not check whether a key appears in both schemas.
- Visit counts here use the page-visit definition and differ from the summary-table definition used on the Validated visits page.
