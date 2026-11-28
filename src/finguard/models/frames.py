"""Conversion of feature rows into LightGBM-ready frames (shared by training and serving)."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
import polars as pl

from finguard.features.transactions import CATEGORICAL


def to_pandas(df: pl.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Categoricals as pandas categories, booleans as numbers, infinities as missing."""
    numeric = [c for c in columns if c not in CATEGORICAL]
    out = df.select(
        *[pl.col(c).cast(pl.String) for c in CATEGORICAL],
        *[pl.col(c).cast(pl.Float32) for c in numeric],
    ).with_columns(
        [pl.when(pl.col(c).is_infinite()).then(None).otherwise(pl.col(c)).alias(c) for c in numeric]
    )
    pdf = out.to_pandas()
    for c in CATEGORICAL:
        pdf[c] = pdf[c].astype("category")
    return pdf[columns]


def align_categories(frame: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    for c in CATEGORICAL:
        frame[c] = pd.Categorical(frame[c], categories=reference[c].cat.categories)
    return frame


def apply_categories(frame: pd.DataFrame, categories: Sequence[Sequence[str]]) -> pd.DataFrame:
    """Use the category lists stored in a trained booster (``pandas_categorical``)."""
    for c, cats in zip(CATEGORICAL, categories, strict=True):
        frame[c] = pd.Categorical(frame[c].astype(str), categories=list(cats))
    return frame
