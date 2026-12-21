# FPT Shop — quality audit and pilot (2026-12-19)

## Scope and outcome

Read-only audit of the previous interim/raw was followed by offline remapping, then a 25-URL FPT pilot. The selected list was exactly the saved 25-URL sample from the prior run. Playwright captured six successful product pages before its event log stopped flushing; the run was resumed using its raw checkpoint and the remaining URLs were fetched through the existing public SSR/RSC parser. Five failed/basic-phone URLs from the incomplete portion were retried once. No 403/429/503, CAPTCHA, or challenge was observed. Raw runs are retained separately at `data/raw/fptshop/20261219_105051_274194` and `data/raw/fptshop/20261219_105557_870364`.

The combined pilot produced 15 retailer–variant offers from 11 smartphone product pages. Nine selected URLs had no valid public offer, four were classified as feature/basic phones, and one was excluded because its 2.4-inch screen identified a non-smartphone. After deduplication and scope filtering, `data/interim/fptshop.csv` contains 15 rows across 10 model families and 9 brands. It has no duplicate `offer_id`, retailer–variant pair, or product URL; no out-of-scope Sumo/basic-phone row remains.

## Before and after audit

| Check | Before remap (existing interim) | After remap + pilot |
|---|---:|---:|
| Rows | 16 | 15 |
| Model families | 11 | 10 |
| Brands | 10 | 9 |
| Out-of-scope basic phone | 1 (Viettel Sumo T2 4G) | 0 |
| Duplicate `offer_id` / retailer–variant | 0 / 0 | 0 / 0 |
| `front_camera_mp` missing | 100.0% | 0.0% |
| `charging_watt` missing | 75.0% | 100.0% |
| `has_ois` missing | 81.2% | 73.3% |
| `is_foldable` missing | 100.0% | 100.0% |
| Invalid `screen_type=FHD+` | 1 cell | 0 cells |
| Chipset sentinel `Đang cập nhật` | 1 cell | 0 cells |
| Repository pilot validator | PASS (schema only) | PASS (schema only) |

The interim has the exact 26 canonical columns, UTF-8 BOM, NFC text, positive integer prices, and at least 14 populated business features per row (median 16). Other missing rates are: `screen_type` 13.3%, `refresh_rate` 33.3%, `battery_mah` 20.0%, `has_5g` 13.3%, `has_ois` 73.3%, `is_foldable` 100%, and `charging_watt` 100%. `RAM`, storage, chipset, screen size, resolution, both camera fields, OS, and release year are complete in this pilot. Blank foldable/OIS/charging fields remain blank unless the source explicitly states a value. In particular, an included charger wattage is not treated as the phone's wired charging limit.

Current FPT price summary (VNĐ): 15 rows; min 3,390,000; median 15,250,000; mean 16,009,333; max 49,990,000. The existing IQR/MAD audit flagged no price rows for manual outlier review.

## Root cause classification

| Finding | Classification and evidence |
|---|---|
| Selfie camera missing 100% | Parser mapping bug. Raw drawer fields used group `Camera Selfie` and label `Resolution camera`; mapping only recognized `độ phân giải`. Mapping now accepts both labels and still extracts the main rear camera from the first primary-resolution row. |
| FHD+ stored as `screen_type` | Parser normalization bug. FPT's `Công nghệ màn hình` value was FHD+ while the same raw table had a conflicting pixel resolution. `screen_type` now accepts recognized panel technologies only; the false label is blank. |
| `Đang cập nhật` chipset | Parser sentinel bug. Such values are now dropped before CSV output. |
| Sumo T2 included | Scope filter bug. Raw identifies 2.4-inch display and 128 MB storage; remapper and crawler now exclude screens under 3 inches, in addition to basic-phone labels. |
| iPhone physical RAM / duplicate variants | Mapping and identity issue. The current product drawer explicitly gives 6 GB RAM; remapping applies that page-level value to its storage variants, then collapses a matching same-URL/SKU alias that previously lacked RAM. No RAM was inferred from a model name. |
| Xiaomi 15T Pro drawer count 0 in the prior run | Extraction failure was transient to the old browser/drawer run. The new Playwright raw fixture contains 61 drawer spec rows, and offline remapping now fills the previously absent chipset, screen, camera, and release-year fields. |
| Charging wattage and foldable flag remain missing | No verified positive values were extracted from the relevant specs. This audit does not attribute these cells to parser failure or infer negative binary values. |

## Pilot review sample

Two of 15 final offers (13.3%) were checked against retained raw evidence, exceeding the 10% review target; one rejected product URL was also checked:

- Xiaomi 15T Pro: raw SKU offer 17,990,000 VNĐ, MediaTek Dimensity 9400+, AMOLED, selfie camera 32 MP; the interim row matches.
- Samsung Galaxy A06 5G: raw SKU offer 3,920,000 VNĐ, MediaTek Dimensity 6300, 6.7-inch display and selfie camera 8 MP; the interim row matches.
- Viettel Sumo T2 4G: raw table states 2.4-inch screen and 128 MB storage; it is rejected as outside the smartphone scope.

## Test and acceptance results

- `uv sync --locked`: completed; lockfile unchanged.
- `uv run python -m pytest -q`: 14 passed, one existing Starlette/httpx deprecation warning.
- `uv run python -m smartprice.validate data/interim/fptshop.csv --pilot`: PASS, 15 rows and 10 families.
- `uv run python -m smartprice.validate data/interim/xtmobile.csv --pilot`: PASS, unchanged 19-row XTmobile pilot.
- `uv run python data/collection/audit_fptshop.py`: schema pass, NFC pass, minimum feature count 14, no IQR/MAD outlier flags.

The accepted set has 15 observed FPT retailer–variant rows. It is a quality refresh, not evidence of 15 net-new configurations: the pilot largely revisited known FPT models, while one out-of-scope row was removed. Combined with XTmobile, the current interim sources have 34 rows and 20 families; the target of 1,000 is not close. The earlier 218-product sitemap count is not proof of 218 eligible, uniquely priced offers. More retailer catalogs and coordination with TV2/TV3 are necessary; do not extrapolate this pilot into a guarantee.

## Follow-up limits

No additional source or batch crawl was started. XTmobile's standalone ToS confirmation still needs a documented resolution before further access. Continue with a reviewed FPT batch only after checking the latest price/variant evidence and monitoring completeness; if repeated Playwright navigation hangs, retain the SSR fallback's raw provenance and missing specs. Do not treat a successful repository validator as confirmation of legal access or semantic accuracy.

## Expanded crawl update — 2026-12-21

After the user's explicit direction to proceed with publicly available product facts, the refreshed phone sitemap returned 219 distinct product URL candidates. 103 were already covered in prior checkpoints; 116 new URLs were processed in three batches of 50, 50 and 16. Event totals: 64 pages with offers, 41 `no_valid_price`, 8 feature phones and 3 `no_initial_state`. 90 offer rows were emitted and merged; 15 existing rows were preserved. Final interim count is **105** (net +90), 69 families, 105 variants and 9 brands. No 403/429/503, CAPTCHA or challenge occurred. The last sitemap refresh still returned 219; the current snapshot has been exhausted.

`smartprice.validate --pilot` passes at 105 rows and 69 families. Duplicate `offer_id`, retailer–variant and source URL counts are zero. FPT audit found no schema errors, normalization violations or out-of-scope phone markers. The minimum business-feature count is 5 (median 8). Missing optional features are recorded rather than imputed: chipset 85.7%, screen type 87.6%, RAM 13.3%, resolution width/height 85.7%, refresh rate 90.5%, rear camera 22.9%, front camera 85.7%, battery 88.6%, charging watt 100%, release year 85.7%, 5G 40%, OIS 96.2% and foldable 100%.

Manual review checked 10 seeded random new rows against retained raw SKU, storage and public price; all 10 matched. Five high-price iPhone storage rows flagged by the audit also matched in-stock SKU-specific variant prices in raw and were retained. They were not conditional card/finance offers or strikethrough prices.

The raw product run folders are `20261221_155316_405608`, `20261221_155855_276841` and `20261221_160405_136565`. Dry-run inventory refreshes are `20261221_155257_379943` and `20261221_160942_426667`. Final interim SHA-256: `A6BC6177B902756EFE801FC4089333C88252CB3D1C9238B7754E962394E8066B`. The source log records cumulative URL/row counts and status.
