"""TV3 owns this module; implement reusable, importable feature transformations."""

def build_feature_transformer():
    """Return an unfitted sklearn-compatible transformer (DataFrame -> DataFrame).

    TODO: implement safe PPI/pixel count/phone age/chip family etc. Handle missing
    data and division by zero. No target-derived features. Align with TV2.
    """
    raise NotImplementedError("TV3: implement feature engineering and ablation.")
