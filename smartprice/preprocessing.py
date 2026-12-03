"""TV2 owns this module. Implement after reviewing the data schema and EDA."""

def build_preprocessor(*, scale_numeric=False):
    """Return an unfitted sklearn ColumnTransformer (fit only in train folds).

    TODO: decide columns after coordinating with TV3; use SimpleImputer,
    OneHotEncoder(handle_unknown='ignore'), and scaling for linear models.
    Do not include the target, IDs or URLs. Record all choices in notebook 02.
    """
    raise NotImplementedError("TV2: implement preprocessing before model training.")
