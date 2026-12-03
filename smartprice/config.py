"""Single source of truth for column names. Change only via a reviewed PR."""
SEED = 42
TARGET = "sale_price_vnd"
GROUP = "model_family_id"
ROW_ID = "offer_id"
CATEGORICAL = ["brand", "chipset", "screen_type", "os", "retailer"]
NUMERIC = ["ram_gb", "storage_gb", "screen_size", "resolution_width", "resolution_height",
           "refresh_rate", "rear_camera_mp", "front_camera_mp", "battery_mah", "charging_watt", "release_year"]
BINARY = ["has_5g", "has_ois", "is_foldable"]
FEATURES = CATEGORICAL + NUMERIC + BINARY
# Date is context for deterministic feature engineering, not an identifier feature.
MODEL_INPUT = FEATURES + ["collected_at"]
COLUMNS = ["offer_id", "model_family_id", "variant_id", "model_name", "brand", "chipset",
           "ram_gb", "storage_gb", "screen_size", "screen_type", "resolution_width", "resolution_height",
           "refresh_rate", "rear_camera_mp", "front_camera_mp", "battery_mah", "charging_watt",
           "has_5g", "has_ois", "is_foldable", "os", "release_year", "retailer", "collected_at", "source_url", TARGET]
REQUIRED = [ROW_ID, GROUP, "variant_id", "model_name", "brand", "retailer", "collected_at", "source_url", TARGET]
