"""Silver layer: conformed, deduplicated, enriched entities (pure transformations).

- ``fx_rates``: USD value of each currency, derived from cross-currency payments
  (median of implied rates, robust to the dataset's outliers).
- ``transactions``: one row per ``tx_id`` (latest delivery wins), USD amounts,
  account keys, behaviour flags and the laundering typology when known.
- ``accounts``: conformed account dimension (``bank:account`` key; the same account
  number exists in several banks).
- ``laundering_attempts``: one row per ground-truth attempt, with match statistics.
"""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl

# Natural key of a payment, used to attach pattern rows to transactions.
NATURAL_KEY = [
    "timestamp",
    "from_bank",
    "from_account",
    "to_bank",
    "to_account",
    "amount_paid",
    "payment_currency",
    "amount_received",
    "receiving_currency",
    "payment_format",
]
BASE_CURRENCY = "US Dollar"


def derive_fx_rates(bronze_tx: pl.LazyFrame) -> pl.DataFrame:
    """``currency``, ``usd_per_unit``, ``n_obs``, ``spread`` (P90-P10 over median)."""
    implied = (
        bronze_tx.filter(
            (pl.col("payment_currency") != pl.col("receiving_currency"))
            & (pl.col("amount_paid") > 0)
            & (pl.col("amount_received") > 0)
        )
        .with_columns(
            (
                pl.col("amount_received").cast(pl.Float64) / pl.col("amount_paid").cast(pl.Float64)
            ).alias("ratio")
        )
        .filter(
            (pl.col("payment_currency") == BASE_CURRENCY)
            | (pl.col("receiving_currency") == BASE_CURRENCY)
        )
        .select(
            pl.when(pl.col("payment_currency") == BASE_CURRENCY)
            .then(pl.col("receiving_currency"))
            .otherwise(pl.col("payment_currency"))
            .alias("currency"),
            # paid USD -> received X: ratio = X per USD; paid X -> received USD: ratio = USD per X
            pl.when(pl.col("payment_currency") == BASE_CURRENCY)
            .then(1 / pl.col("ratio"))
            .otherwise(pl.col("ratio"))
            .alias("usd_per_unit"),
        )
    )
    rates = (
        implied.group_by("currency")
        .agg(
            pl.col("usd_per_unit").median().alias("median"),
            pl.col("usd_per_unit").quantile(0.9).alias("p90"),
            pl.col("usd_per_unit").quantile(0.1).alias("p10"),
            pl.len().alias("n_obs"),
        )
        .select(
            "currency",
            pl.col("median").alias("usd_per_unit"),
            pl.col("n_obs").cast(pl.Int64),
            ((pl.col("p90") - pl.col("p10")) / pl.col("median")).alias("spread"),
        )
        .collect()
    )
    base = pl.DataFrame(
        {"currency": [BASE_CURRENCY], "usd_per_unit": [1.0], "n_obs": [0], "spread": [0.0]},
        schema=rates.schema,
    )
    return pl.concat([base, rates]).sort("currency")


def conform_transactions(
    bronze_tx: pl.LazyFrame,
    fx: pl.DataFrame,
    patterns: pl.LazyFrame | None = None,
    processed_at: datetime | None = None,
) -> pl.LazyFrame:
    processed_at = processed_at or datetime.now(UTC)
    rates = fx.lazy().select("currency", "usd_per_unit")

    tx = (
        bronze_tx.sort("_ingested_at")
        .unique(subset="_tx_id", keep="last")
        .join(
            rates.rename({"currency": "payment_currency", "usd_per_unit": "_paid_rate"}),
            on="payment_currency",
            how="left",
        )
        .join(
            rates.rename({"currency": "receiving_currency", "usd_per_unit": "_recv_rate"}),
            on="receiving_currency",
            how="left",
        )
    )
    if patterns is not None:
        labels = patterns.select([*NATURAL_KEY, "attempt_id", "typology"]).unique(
            subset=NATURAL_KEY, keep="first"
        )
        tx = tx.join(labels, on=NATURAL_KEY, how="left")
    else:
        tx = tx.with_columns(
            pl.lit(None, pl.String).alias("attempt_id"), pl.lit(None, pl.String).alias("typology")
        )

    from_id = pl.concat_str([pl.col("from_bank"), pl.lit(":"), pl.col("from_account")])
    to_id = pl.concat_str([pl.col("to_bank"), pl.lit(":"), pl.col("to_account")])
    return tx.select(
        pl.col("_tx_id").alias("tx_id"),
        "timestamp",
        pl.col("timestamp").dt.date().alias("tx_date"),
        from_id.alias("from_account_id"),
        to_id.alias("to_account_id"),
        "from_bank",
        "to_bank",
        "amount_paid",
        "payment_currency",
        "amount_received",
        "receiving_currency",
        "payment_format",
        (pl.col("amount_paid").cast(pl.Float64) * pl.col("_paid_rate")).alias("amount_paid_usd"),
        (pl.col("amount_received").cast(pl.Float64) * pl.col("_recv_rate")).alias(
            "amount_received_usd"
        ),
        (pl.col("payment_currency") != pl.col("receiving_currency")).alias("is_cross_currency"),
        (from_id == to_id).alias("is_self_transfer"),
        "is_laundering",
        "attempt_id",
        "typology",
        pl.col("_channel").alias("source_channel"),
        pl.col("_ingested_at").alias("ingested_at"),
        pl.lit(processed_at).cast(pl.Datetime("us", "UTC")).alias("processed_at"),
    )


def derive_accounts(silver_tx: pl.LazyFrame) -> pl.LazyFrame:
    sides = [
        silver_tx.select(
            pl.col(f"{side}_account_id").alias("account_id"),
            pl.col(f"{side}_bank").alias("bank_id"),
            "timestamp",
        )
        for side in ("from", "to")
    ]
    return (
        pl.concat(sides)
        .group_by("account_id")
        .agg(
            pl.col("bank_id").first(),
            pl.col("timestamp").min().alias("first_seen_at"),
            pl.col("timestamp").max().alias("last_seen_at"),
        )
        .with_columns(
            pl.col("account_id").str.split_exact(":", 1).struct[1].alias("account_number")
        )
        .select("account_id", "bank_id", "account_number", "first_seen_at", "last_seen_at")
    )


def derive_attempts(patterns: pl.LazyFrame, silver_tx: pl.LazyFrame) -> pl.DataFrame:
    expected = patterns.group_by("attempt_id").agg(
        pl.col("typology").first(),
        pl.col("detail").first(),
        pl.len().alias("n_pattern_rows"),
    )
    matched = (
        silver_tx.filter(pl.col("attempt_id").is_not_null())
        .group_by("attempt_id")
        .agg(
            pl.len().alias("n_matched"),
            pl.col("amount_paid_usd").sum().alias("total_usd"),
            pl.col("timestamp").min().alias("first_tx_at"),
            pl.col("timestamp").max().alias("last_tx_at"),
            pl.concat_list("from_account_id", "to_account_id")
            .explode()
            .n_unique()
            .alias("n_accounts"),
        )
    )
    return (
        expected.join(matched, on="attempt_id", how="left")
        .with_columns(pl.col("n_matched").fill_null(0).cast(pl.Int64))
        .with_columns((pl.col("n_matched") / pl.col("n_pattern_rows")).alias("match_rate"))
        .sort("attempt_id")
        .collect()
    )
