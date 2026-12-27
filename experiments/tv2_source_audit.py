"""Compare only v1.2 train offers with local source evidence. No network access."""
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

from experiments.tv2_random_forest import ROOT, read_package
from smartprice.config import TARGET
from smartprice.validate import load_dataset


def parse_price_match(job):
    page, crawler, row = job
    offer, _ = crawler.extract_offer(row.source_url, page.read_text(encoding="utf-8"))
    return bool(offer and str(offer[TARGET]) == row.sale_price_vnd)


def audit(train, data_dir):
    files = sorted((data_dir / "interim").glob("*.csv"))
    if not files:
        raise FileNotFoundError("No local interim CSVs")
    local = pd.concat([load_dataset(p) for p in files], ignore_index=True)
    keys = ["source_url", "collected_at", TARGET]
    matched = train[keys].merge(local[keys].drop_duplicates(), how="left",
                                on=keys, indicator=True, validate="many_to_one")
    checks = train[["retailer"]].reset_index(drop=True)
    checks["offers"] = 1
    checks["url_match"] = train.source_url.isin(local.source_url).to_numpy()
    checks["url_date_price_match"] = matched["_merge"].eq("both")
    checks["html_found"] = 0
    checks["parsed_price_match"] = 0
    jobs = {}
    for i, row in enumerate(train.itertuples()):
        if row.retailer not in {"cellphones", "clickbuy", "dienmaycholon",
                                "hoangha", "mediamart", "minhtuan"}:
            continue
        crawler = import_module("data.collection.crawl_" + row.retailer)
        slug = Path(urlsplit(row.source_url).path).stem
        if row.retailer == "cellphones":
            slug = crawler.get_slug(row.source_url)
        page = data_dir / "raw" / row.retailer / row.collected_at / (slug + ".html")
        if page.is_file():
            checks.loc[i, "html_found"] = 1
            jobs[i] = page, crawler, row
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, ok in zip(jobs, pool.map(parse_price_match, jobs.values())):
            if ok:
                checks.loc[i, "parsed_price_match"] = 1
    return checks.groupby("retailer").sum()


if __name__ == "__main__":
    # The standalone crawlers import crawler_template from their script directory.
    sys.path.insert(0, str(ROOT / "data/collection"))
    train, _ = read_package(ROOT / "data/splits")
    report = audit(train, ROOT / "data")
    print(report.to_string())
    print(report.sum())
