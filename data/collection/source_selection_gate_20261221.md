# Source selection gate — 2026-12-21

**Tóm tắt cập nhật:** Áp dụng trạng thái `ELIGIBLE`, `NEEDS_REVIEW`, `RESTRICTED`, `ACCESS_DENIED`, `ASSIGNED`, `EXHAUSTED`. Đã rà 20 nguồn. Không có nguồn mới vừa không trùng phân công vừa có robots/terms đủ rõ để chạy crawl tự động ngay. Không chạy crawl sản phẩm mới. Giữ nguyên 15 dòng FPT Shop và 19 dòng XTmobile.

## Decision

No new TV4 retailer was ready for automated collection at this check. A missing or ambiguous policy is `NEEDS_REVIEW`, while an explicit bot ban or restriction on copying/storing content is `RESTRICTED`; neither is relabeled as access denial. This survey made **zero** new product requests and created no new product raw run or interim file. The FPT and XTmobile CSVs remain intact.

## Assignment and evidence

The local team workflow assigns CellphoneS and Hoàng Hà to TV2, TGDD and Viettel Store to TV3, and FPT/Di Động Việt to TV4. Existing remote branches and merged [PR #3](https://github.com/thongbin26/SmartPrice/pull/3), [PR #6](https://github.com/thongbin26/SmartPrice/pull/6), and [PR #8](https://github.com/thongbin26/SmartPrice/pull/8) confirm additional collectors: TV2 owns Clickbuy, Minh Tuấn and MediaMart; TV3 owns MobileCity and Nguyễn Kim. Their source logs describe prior pilot/full runs, but typically label `allowed` based on robots alone. Those entries do not resolve this survey's separate data-reuse gate. No TV4 crawler was created for their sources.

| Source | Classification | Evidence / reason |
|---|---|---|
| XTmobile | **RESTRICTED** for expansion | [Published site rules](https://www.xtmobile.vn/chinh-sach-bao-mat-thong-tin), section VII, require consent before members copy/distribute/provide the service to third parties. No applicable grant found. The existing 19-row pilot remains. |
| CellphoneS, Hoàng Hà, Clickbuy, Minh Tuấn, MediaMart | **ASSIGNED** | TV2 branch `origin/feat/crawl-hoangha`, source log, and [PR #3](https://github.com/thongbin26/SmartPrice/pull/3). [Minh Tuấn's terms](https://minhtuanmobile.com/chinh-sach-quy-dinh-chung/) explicitly limit content use and storage; already assigned to TV2. |
| TGDD, Viettel Store, MobileCity, Nguyễn Kim | **ASSIGNED** | TV3 branch `origin/feat/crawl-tgdd`, source log, and [PR #6](https://github.com/thongbin26/SmartPrice/pull/6). MobileCity has a noted `ai-train=no` signal; no TV4 duplicate crawl. |
| FPT Shop | **RESTRICTED** | [Terms](https://fptshop.com.vn/ho-tro/tos) and [expansion gate](fptshop_expansion_gate_20261221.md). Prior 15 offers preserved. |
| Di Động Việt | **RESTRICTED** | [Terms, section 3](https://didongviet.vn/chinh-sach-su-dung.html) limit use to personal/noncommercial and restrict copying/downloading/storing/transmitting content beyond ordinary browser use. |
| 24hStore | **RESTRICTED** | [Use policy](https://24hstore.vn/chinh-sach-su-dung-ct63) permits personal/noncommercial viewing/download/printing with citation and restricts other copying/storage/transmission. |
| Di Động Mới | **RESTRICTED** | [Terms](https://didongmoi.vn/dieu-khoan-va-dieu-kien/) prohibit third-party/commercial use without written permission and reserve content rights. |
| Bạch Long Mobile | **RESTRICTED** | [Terms](https://bachlongmobile.com/dieu-khoan-su-dung/) require written consent to copy/distribute/provide its service to a third party. |
| 126.vn | **RESTRICTED** | [Terms](https://126.vn/dieu-khoan-su-dung/) §6 expressly prohibits bots/crawlers/scrapers without permission. Catalog emphasizes used phones; too narrow for 366 additional valid rows. |
| ShopDunk | **NEEDS_REVIEW** | Its [public iPhone category](https://shopdunk.com/iphone) lists 34 products and shows conditions-based offers alongside prices. The current terms and robots policy were inaccessible in this check; no scraping occurred. It is Apple-only, so low diversity and volume even if cleared. |
| Đức Huy Mobile | **NEEDS_REVIEW** | [Terms](https://www.duchuymobile.com/dieu-khoan-su-dung) protect site content; exact application to extracting factual price/spec fields is unclear. The website also describes a multi-merchant exchange, complicating retailer attribution. |
| Điện Thoại 102 | **NEEDS_REVIEW** | [Retailer homepage](https://dienthoai102.vn/) is visible and sells phones, but no current terms/robots clearance or catalog count established. |
| HnamMobile | **OUT_OF_SCOPE** | [Retail operations ceased in 2025](https://vietnamnet.vn/hnammobile-thong-bao-ngung-hoat-dong-tu-1-10-2025-2447138.html). |
| Di Động Thông Minh | **OUT_OF_SCOPE** | Its [operating rules](https://didongthongminh.vn/quy-che-hoat-dong) describe independently priced partner shops; see existing [TV4 report](tv4_new_sources_report.md). |

MobileCity's [footer policies](https://mobilecity.vn/) and Clickbuy's [public catalog](https://clickbuy.com.vn/) were reviewed, but both already have team owners. They were not re-scored or crawled. A search for product feeds found [KiotViet Public API](https://www.kiotviet.vn/huong-dan-su-dung-kiotviet/retail-ket-noi-api/public-api/), which requires each shop's admin-created client credentials and bearer token. It is a possible permission-based integration after retailer participation, not an open source of all retailers' offers. Marketplace affiliate APIs lack the direct, stable retailer attribution required by the current schema.

## 100-point evaluation rubric

| Criterion | Maximum | Evidence from XTmobile pilot | Score |
|---|---:|---|---|
| Reliable public, SKU-specific price | 25 | 19 accepted offers from 25 pilot URLs; 6 rejected as mixed with `Likenew` options | — |
| Feasible product volume | 25 | No authorized full-catalog count or yield measurement | — |
| Specification completeness | 25 | Existing pilot missing report in [TV4 report](tv4_new_sources_report.md) | — |
| Brand and price diversity | 15 | Pilot has 2 brands and 10 families, so coverage is unproven | — |
| Crawler implementation/maintenance cost | 10 | SSR parser exists, but source rights gate fails | — |

No total score is assigned to blocked or unreviewed sources: rights and ownership are gates, and the evidence does not support full-volume estimates. `NEEDS_REVIEW` sources remain candidates for policy review; this report does not call them restricted.

## Quantity and next action

This worktree retains **15 FPT + 19 XTmobile = 34** interim rows. The merged team's [checkpoint PR #7](https://github.com/thongbin26/SmartPrice/pull/7) reports a separate **943-row** pilot snapshot, 57 short of 1,000; it is not present as a verifiable local dataset here and must not be added to the 34 as if independent. The 1,000-row goal remains unverified, especially after review of site reuse terms. No net-new source rows were collected in this survey.

Resolve the block by obtaining a written, source-specific grant for automated collection and reuse of product price/spec data (including scope, rate limit, retention, and attribution), or obtain an authorized retailer product feed. Then recheck robots and site terms, inventory variants, run a 20–50 URL pilot, validate the 26-column interim data, and only then scale in batches. Have TV1/TV2 review whether prior source data can be used in the official dataset under each source's actual terms before claiming 1,000 observations.

## Local data and verification

The existing FPT CSV has 15 rows, 10 families, 15 variants and 9 brands; XTmobile has 19 rows, 10 families, 19 variants and 2 brands. Both have the exact 26 columns, zero duplicate `offer_id` and zero duplicate retailer–variant pairs. XTmobile's price bands are 0 below 5 million, 2 at 5–10 million, 4 at 10–20 million, 9 at 20–40 million and 4 above 40 million VNĐ. Its pilot missing rates include `refresh_rate` 89.5%, `rear_camera_mp` 36.8%, `front_camera_mp` 47.4%, `release_year` and `is_foldable` 100%; other rates are printed by the validator. No new samples were collected and no out-of-scope phone was reintroduced.

`crawl_xtmobile.py` now refuses to start without a JSON permission record that states source, automated collection and dataset reuse rights plus a grant URL. The old `--tos-confirmed` flag no longer opens the gate. Future authorized writes merge old and new offers by retailer–variant and atomically replace the interim CSV; a regression test covers preservation of previous rows. The existing `source_log_xtmobile.csv` was corrected to show the rights blocker, while retaining the pilot result and its original date. This code change made no product request.

Verification: `uv sync --locked` passed; `uv run python -m pytest -q` reported **16 passed**; `smartprice.validate --pilot` passed for both existing CSVs. Running XTmobile with `--limit 1` and no permission record exited before any network or raw run. SHA-256 remained `D824C144E14BAEF803634F900967BCE1F548BAE229CA1F91204BEB155BEEE805` (FPT) and `B6CC1EFFB7A54517BE197B25DF66F6A52026BE5712972F9D415F415CF9F3A3C0` (XTmobile). These tests establish data preservation and schema compliance, not source authorization.

The read-only XT audit reported zero duplicate IDs/URLs, zero used markers in accepted titles or URLs, zero sentinel cells and zero PII patterns in interim/raw; 6 of 25 old pilot URLs had been rejected as used/imported. Its flagged 2 TB iPhone price and same-storage Galaxy A57 RAM tiers were already checked against retained raw in the earlier TV4 report. The FPT audit reported zero schema/consistency errors, at least 14 populated business features per row and no IQR/MAD price flags. A Windows cp1252 console initially displayed valid Vietnamese UTF-8 text as replacement characters; codepoint inspection of the CSV confirmed intact text, so no data correction was made.
