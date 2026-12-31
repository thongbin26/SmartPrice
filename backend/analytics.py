"""Aggregates for the analysis pages. Independent of the model; never returns single offers."""
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from experiments.tv1_evaluation import frozen_train
from experiments.tv1_verify import read_report
from smartprice.config import GROUP, TARGET

from .errors import log

DATASET_VERSION = "v1.2"  # frozen_train() accepts no other version.
BASELINE = "dummy_median"
MIN_OFFERS_FOR_PRICE = 5
BIN_WIDTH = 4_000_000
RETAILERS = {"cellphones": "CellphoneS", "clickbuy": "Clickbuy", "dienmaycholon": "Điện Máy Chợ Lớn",
             "hoangha": "Hoàng Hà Mobile", "mediamart": "MediaMart", "minhtuan": "Minh Tuấn Mobile",
             "nguyen-kim": "Nguyễn Kim", "the-gioi-di-dong": "Thế Giới Di Động", "viettel-store": "Viettel Store",
             "xtmobile": "XTmobile"}


class MarketFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")  # A misspelt filter must not return unfiltered numbers.
    brand: list[str] = Field(default_factory=list)
    retailer: list[str] = Field(default_factory=list)
    ram_gb: list[PositiveInt] = Field(default_factory=list)
    storage_gb: list[PositiveInt] = Field(default_factory=list)


def load_or_none(what, read, folder):
    """A broken package must not take the server down; the endpoint reports 503 instead."""
    try:
        return read(folder)
    except Exception as exc:
        log.warning("%s unavailable: %s: %s", what, type(exc).__name__, exc)
        return None


def load_market(folder):
    return load_or_none("market data", lambda path: frozen_train(path)[0], folder)


def load_scores(folder):
    return load_or_none("model scores", lambda path: models_summary(*read_report(path)), folder)


def counts(df):
    return {"offers": len(df), "variants": int(df.variant_id.nunique()), "families": int(df[GROUP].nunique())}


def price_stats(price):
    if len(price) < MIN_OFFERS_FOR_PRICE:
        return dict.fromkeys(("median_vnd", "q1_vnd", "q3_vnd"))
    return {"median_vnd": round(price.median()), "q1_vnd": round(price.quantile(0.25)),
            "q3_vnd": round(price.quantile(0.75))}


def histogram(price):
    if len(price) < MIN_OFFERS_FOR_PRICE:
        return None
    bins = (price // BIN_WIDTH).astype(int).value_counts()
    return {"bin_width_vnd": BIN_WIDTH, "bins": [
        {"from_vnd": i * BIN_WIDTH, "to_vnd": (i + 1) * BIN_WIDTH, "offers": int(bins.get(i, 0))}
        for i in range(bins.index.max() + 1)]}


def grouped(df, columns):
    """One entry per group, with missing keys kept as null."""
    return [{name: None if pd.isna(value) else value if isinstance(value, str) else int(value)
             for name, value in zip(columns, key)} | counts(part) | price_stats(part[TARGET])
            for key, part in df.groupby(columns, dropna=False)]


def by_name(df, column):
    groups = sorted(grouped(df, [column]), key=lambda g: (-g["offers"], g[column]))
    return [{"key": (key := group.pop(column)), "label": RETAILERS.get(key, key) if column == "retailer" else key, **group}
            for group in groups]


def market_summary(offers, filters):
    df = offers.assign(**{c: pd.to_numeric(offers[c]) for c in ("ram_gb", "storage_gb", "release_year", TARGET)})
    source = {"dataset_version": DATASET_VERSION, "partition": "train",
              "date_from": df.collected_at.min(), "date_to": df.collected_at.max()}
    chosen = filters.model_dump()
    for column, values in chosen.items():
        if values:
            df = df[df[column].isin(values)]
    enough = len(df) >= MIN_OFFERS_FOR_PRICE
    dated = df[df.release_year.notna()]
    return {
        "source": source, "filters": chosen,
        "counts": counts(df) | {"retailers": int(df.retailer.nunique())},
        "price": price_stats(df[TARGET]) if enough else None,
        "histogram": histogram(df[TARGET]),
        "by_brand": by_name(df, "brand"), "by_retailer": by_name(df, "retailer"),
        "by_ram_storage": grouped(df, ["ram_gb", "storage_gb"]),
        "by_release_year": {"missing_offers": len(df) - len(dated), "items": grouped(dated, ["release_year"])},
    }


def models_summary(meta, folds, summary):
    models = []
    for row in summary.to_dict("records"):
        scores = folds[folds.model.eq(row["model"])].sort_values("fold").mae_vnd
        models.append({"model": row["model"]}
                      | {k: round(row[k]) for k in ("mae_vnd_mean", "mae_vnd_std", "rmse_vnd_mean", "train_mae_vnd_mean")}
                      | {k: row[k] for k in ("r2_mean", "mape_pct_mean", "mae_gain_pct")}
                      | {"fold_mae_vnd": [round(v) for v in scores]})
    # The last five stay null until a validated result file for each is merged.
    return {"run_id": meta["run_id"], "partition": meta["partition"], "candidate": meta["candidate"],
            "offers": meta["rows"], "families": meta["groups"], "baseline": BASELINE, "models": models, "tuning": None, "error_analysis": None,
            "global_importance": None, "interval_evaluation": None, "test": None}
