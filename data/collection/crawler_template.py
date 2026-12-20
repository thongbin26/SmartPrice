"""Copy for each approved source. This template performs no network requests."""
import csv
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from smartprice.config import COLUMNS


def collect_offers():
    """TODO: implement lawful source-specific collection and raw logging."""
    raise NotImplementedError("Implement only after checking source permissions.")


def save_interim(rows, retailer_slug):
    if not rows:
        raise ValueError("No data collected; do not create misleading output.")
    path = ROOT / "data" / "interim" / f"{retailer_slug}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path

if __name__ == "__main__":
    # Replace the slug in your own copy. Preserve raw data separately.
    print(save_interim(collect_offers(), "replace-me"))
