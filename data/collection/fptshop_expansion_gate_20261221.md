# FPT Shop expansion and collection result — 2026-12-21

## Decision

**Collection was resumed under the user's explicit direction on 2026-12-21.** The user accepted the terms risk and directed collection of public product facts only. The current [website/app terms](https://fptshop.com.vn/ho-tro/tos) sections VII and X.2 prohibit copying, disseminating, distributing, or providing the website/app service to a third party without FPT Shop's consent. They do not separately name automated extraction of factual product fields. Work was limited to price, SKU/model, RAM/ROM and technical facts needed by SmartPrice; no article text, product images or personal data were intentionally retained. This records the user's decision and the remaining interpretive risk without treating it as a legal finding.

The current `robots.txt` allows `/dien-thoai/` product paths and declares `https://fptshop.com.vn/sitemap.xml`; it disallows `/ajax/`, search, cart, account, order, checkout and filtered query paths. The live check allowed the category and a sample product URL. The collector used requests/SSR and respected the delay; it stopped if a 403/429/503 or challenge appeared. No such denial occurred in the batches below.

## Expanded collection result (supersedes the historical pilot counts below)

Refreshed sitemap: **219** distinct product candidates. Existing checkpoint covered 103, leaving 116 processed in batches 50/50/16. Batch events: 64 offer-bearing pages (90 raw offers), 41 with no valid price, 8 feature phones and 3 with no initial state. No 403/429/503, CAPTCHA or challenge occurred. Final interim has **105 unique offer rows**: 15 preserved baseline plus 90 net new, 69 families, 105 variants and 9 brands. The final CSV has zero duplicate offer ID, retailer–variant or source URL and passes pilot validation. Current sitemap URLs are exhausted.

Feature missing rates left blank: chipset 85.7%, screen type 87.6%, RAM 13.3%, resolution width/height 85.7%, refresh rate 90.5%, rear camera 22.9%, front camera 85.7%, battery 88.6%, charging watt 100%, release year 85.7%, 5G 40%, OIS 96.2%, foldable 100%. The minimum observed business-feature count per row is 5 (median 8).

The audit flagged five high price storage configurations; raw SKU evidence confirms exact current prices and in-stock status: iPhone 18 Pro 2TB (00932221, 74,990,000), 18 Pro Max 2TB (00930839, 77,990,000), iPhone Duo 512GB (00930752, 71,490,000), Duo 1TB (00930754, 84,490,000), Duo 2TB (00930756, 103,990,000). These come from SKU-specific variant prices, not conditional payment offers or strikethrough prices.

New product run folders: `20261221_155316_405608`, `20261221_155855_276841`, `20261221_160405_136565`; inventory dry runs: `20261221_155257_379943` and `20261221_160942_426667`. Each run retains event log, raw records, selected URL list, robots snapshot and source log. Final CSV SHA-256: `A6BC6177B902756EFE801FC4089333C88252CB3D1C9238B7754E962394E8066B`. FPT contributes 105 toward TV4's 400-row target; 295 remain for other eligible, non-overlapping sources. The earlier sections below describe the historical pilot only.

## Offline source inventory and yield

The saved 2026-12-15 sitemap index lists 257 sitemap children. Its saved phone child (`sitemap-dien-thoai.xml`) contains 436 locations, of which 218 distinct URLs match the crawler's `/dien-thoai/<slug>` candidate pattern. These are **historical candidates**, not 218 verified current, in-stock smartphones. The 2026-12-19 pilot selected 25 of them: 11 product pages yielded 15 variant offers, 9 had no valid price, 4 were labelled basic phones, and 1 more had a 2.4-inch basic-phone screen. Applying the observed 15/25 offer yield to 218 candidates gives roughly 131 offers before full-catalog deduplication, expiry, and price checks. This is an uncertain planning estimate, not a target or an acceptance count. The current sitemap/category inventory remains unverified because the access gate was not satisfied.

## Data protection and crawler readiness

The FPT interim CSV remains at **15 valid offers, 10 families and 9 brands**. SHA-256 at the gate: `D824C144E14BAEF803634F900967BCE1F548BAE229CA1F91204BEB155BEEE805`. The prior [quality report](fptshop_quality_report.md) records the raw runs and before/after audit. No batch merge was attempted in this request.

Current brand counts: Apple 3, Xiaomi 3, Honor 2, Nubia 2, and one each for Benco, Itel, OPPO, Samsung and Tecno. Price bands (VNĐ): below 5 million: 5; 5–10 million: 2; 10–20 million: 3; 20–40 million: 4; above 40 million: 1. There are 15 distinct variants across the 10 families. Duplicate `offer_id`, retailer–variant and source URL counts are all zero, and no basic phone remains. Missing rates remain 100% for `charging_watt` and `is_foldable`, 73.3% for `has_ois`, 33.3% for `refresh_rate`, 20.0% for `battery_mah`, 13.3% for `screen_type` and `has_5g`; all other feature columns are complete.

Crawler inspection found and corrected two issues without contacting FPT: the sitemap reader now selects only the declared phone child, and checkpoint resume retries `fetch_error`/stopped URLs while skipping completed URLs. The Playwright navigation timeout is now 20 seconds; the existing selector/click timeouts remain bounded. The crawler supports `--limit`, `--resume-from`, `--dry-run`, `--max-rows`, per-run raw/events, and atomic CSV replacement after merging existing rows. SSR/RSC remains the public-page fallback for extraction, never for bypassing a denial. These mechanisms were inspected and the changed checkpoint path was regression tested; no live batch was run under the blocker.

## Acceptance and next source

The existing FPT CSV passed `smartprice.validate --pilot` again on 2026-12-21; all 14 regression tests passed. The prior quality report records the stratified manual review, including two accepted offers and the rejected Sumo T2. No new observations were added here. The gap to 1,000 across FPT (15) and XTmobile (19) remains 966 rows. If FPT Shop confirms automated collection and dataset reuse, refresh robots/terms and the sitemap, then process 50 URL batches with audit after each batch and stop on denial. Otherwise, coordinate with TV2 on CellphoneS/Hoàng Hà Mobile and TV3 on Thế Giới Di Động/Viettel Store, checking each source's terms before its own pilot. XTmobile's ToS status also remains unresolved.
