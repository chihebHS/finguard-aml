"""Gold layer: business-ready aggregates (pure transformations).

- ``account_daily``: per account and day, outgoing / incoming flows in USD and the
  number of distinct counterparties. Self-transfers (reinvestments) are counted
  separately and excluded from flows. Base of the behavioural features (phase 3).
- ``daily_kpis``: monitoring KPIs per day (volume, value, laundering rate, mix).
"""

from __future__ import annotations

import polars as pl


def account_daily(silver_tx: pl.LazyFrame) -> pl.LazyFrame:
    flows = silver_tx.filter(~pl.col("is_self_transfer"))
    out = flows.group_by(pl.col("from_account_id").alias("account_id"), "tx_date").agg(
        pl.len().alias("out_count"),
        pl.col("amount_paid_usd").sum().alias("out_usd"),
        pl.col("to_account_id").n_unique().alias("out_counterparties"),
        pl.col("payment_currency").n_unique().alias("out_currencies"),
        pl.col("is_laundering").any().alias("out_any_laundering"),
    )
    inc = flows.group_by(pl.col("to_account_id").alias("account_id"), "tx_date").agg(
        pl.len().alias("in_count"),
        pl.col("amount_received_usd").sum().alias("in_usd"),
        pl.col("from_account_id").n_unique().alias("in_counterparties"),
        pl.col("is_laundering").any().alias("in_any_laundering"),
    )
    selfs = (
        silver_tx.filter(pl.col("is_self_transfer"))
        .group_by(pl.col("from_account_id").alias("account_id"), "tx_date")
        .agg(pl.len().alias("self_transfer_count"))
    )
    keys = ["account_id", "tx_date"]
    counts = [
        "out_count",
        "out_counterparties",
        "out_currencies",
        "in_count",
        "in_counterparties",
        "self_transfer_count",
    ]
    return (
        out.join(inc, on=keys, how="full", coalesce=True)
        .join(selfs, on=keys, how="full", coalesce=True)
        .with_columns(
            [pl.col(c).fill_null(0).cast(pl.Int64) for c in counts]
            + [pl.col(c).fill_null(0.0) for c in ("out_usd", "in_usd")]
            + [
                (
                    pl.col("out_any_laundering").fill_null(False)
                    | pl.col("in_any_laundering").fill_null(False)
                ).alias("any_laundering")
            ]
        )
        .with_columns((pl.col("in_usd") - pl.col("out_usd")).alias("net_usd"))
        .drop("out_any_laundering", "in_any_laundering")
        .sort(keys)
    )


def daily_kpis(silver_tx: pl.LazyFrame) -> pl.LazyFrame:
    return (
        silver_tx.group_by("tx_date")
        .agg(
            pl.len().alias("tx_count"),
            pl.col("amount_paid_usd").sum().alias("total_usd"),
            pl.col("amount_paid_usd").median().alias("median_usd"),
            pl.col("is_laundering").sum().cast(pl.Int64).alias("laundering_count"),
            pl.col("is_laundering").mean().alias("laundering_rate"),
            pl.col("is_cross_currency").mean().alias("cross_currency_share"),
            pl.col("is_self_transfer").mean().alias("self_transfer_share"),
            pl.col("from_account_id").n_unique().alias("active_senders"),
        )
        .sort("tx_date")
    )
