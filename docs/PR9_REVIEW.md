# TV3 crawler review — PR #9

Resolve the older TV3 branch against develop without replacing the integrated notebooks. Retain TV3 TGDD, Viettel Store, Nguyen Kim crawler improvements and the source log; MobileCity remains excluded. Survey filenames are migrated as requested by TV3. Do not append the three revised source CSVs to the consolidated dataset: all 346 retained TV3 offers were matched by source URL and price in the Dec 24 snapshot.

Viettel: use explicit RAM/storage evidence from page/title/URL, reject feature phones/preorders, do not use the last MP value as a front-camera guess; parse charging and battery independently. OIS absence is unknown rather than false, Android skins must not be misclassified as iOS, and explicit product-title network labels take priority. Shared conservative helpers and regression tests cover these cases. Historical dataset correction is separate from crawler code.

Validation: Python compile and pure parser regression tests; no live retailer crawling or end-to-end network test. Run project CI and review before merging to develop. Keep raw/processed retailer dataset CSVs on project Drive, not GitHub.
