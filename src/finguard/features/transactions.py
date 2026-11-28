"""Point-in-time transaction features (behavioural + graph), free of temporal leakage.

Every feature of a transaction at time ``t`` uses only events strictly before ``t``
(rolling windows are ``closed="left"``, so same-minute payments and the transaction
itself are excluded). No absolute date is used as a feature (see the data profile:
the dataset's tail is almost only laundering).

Design notes
- Each payment is an *out* event for the sender and an *in* event for the receiver.
  Rolling sums over this event stream give, for both sides of a payment, the recent
  incoming / outgoing activity (counts, USD, new counterparties).
- Distinct counterparties are approximated by counting *new* edges (first payment
  from A to B). This is O(n) even for hub accounts with 100k+ payments, where a
  rolling ``n_unique`` is quadratic.
"""

from __future__ import annotations

import polars as pl

WINDOWS = ("1h", "24h", "72h")
CATEGORICAL = ["payment_format", "payment_currency", "receiving_currency"]

# Per-event values summed over each rolling window.
_EVENT_VALUES = {
    "out_count": pl.col("is_out").cast(pl.Int32),
    "out_usd": pl.col("usd") * pl.col("is_out"),
    "in_count": (~pl.col("is_out")).cast(pl.Int32),
    "in_usd": pl.col("usd") * ~pl.col("is_out"),
    "new_out_edges": (pl.col("new_edge") & pl.col("is_out")).cast(pl.Int32),
    "new_in_edges": (pl.col("new_edge") & ~pl.col("is_out")).cast(pl.Int32),
}


def _edge_features(tx: pl.LazyFrame) -> pl.LazyFrame:
    edge = ["from_account_id", "to_account_id"]
    first = tx.group_by(edge).agg(pl.col("timestamp").min().alias("_edge_first_ts"))
    reverse = first.rename(
        {
            "from_account_id": "to_account_id",
            "to_account_id": "from_account_id",
            "_edge_first_ts": "_reverse_first_ts",
        }
    )
    return (
        tx.with_columns(
            # payments on the same edge strictly before this one
            (pl.col("timestamp").rank("min").over(edge) - 1)
            .cast(pl.Int32)
            .alias("edge_prior_count")
        )
        .with_columns((pl.col("edge_prior_count") == 0).alias("is_new_edge"))
        .join(reverse, on=edge, how="left")
        .with_columns(
            (pl.col("_reverse_first_ts") < pl.col("timestamp"))
            .fill_null(False)
            .alias("is_reciprocal_edge")
        )
        .drop("_reverse_first_ts")
    )


def _account_windows(tx: pl.LazyFrame) -> pl.LazyFrame:
    """Rolling activity of the sender and of the receiver, before each payment."""
    base = ["tx_id", "timestamp", "amount_paid_usd", "is_new_edge"]
    events = pl.concat(
        [
            tx.select(
                *base, pl.col("from_account_id").alias("account_id"), pl.lit(True).alias("is_out")
            ),
            tx.select(
                *base, pl.col("to_account_id").alias("account_id"), pl.lit(False).alias("is_out")
            ),
        ]
    ).rename({"amount_paid_usd": "usd", "is_new_edge": "new_edge"})
    events = events.sort("account_id", "timestamp").with_columns(
        **{f"_v_{name}": expr for name, expr in _EVENT_VALUES.items()}
    )

    # Row-aligned rolling sums per account; closed="left" excludes the current minute.
    rolling = [
        pl.col(f"_v_{name}")
        .rolling_sum_by("timestamp", window_size=window, closed="left")
        .over("account_id")
        .alias(f"{name}_{window}")
        for window in WINDOWS
        for name in _EVENT_VALUES
    ]
    # Lifetime history (expanding, strictly before the event).
    direction = ["account_id", "is_out"]
    out = events.with_columns(
        *rolling,
        (pl.col("timestamp").rank("min").over("account_id") - 1).alias("prior_events"),
        pl.col("timestamp").min().over("account_id").alias("_first_ts"),
        pl.col("timestamp").shift(1).over(direction).alias("_prev_same_dir_ts"),
        (pl.col("usd").cum_sum().over(direction) - pl.col("usd")).alias("_cum_usd"),
        pl.int_range(pl.len()).over(direction).alias("_cum_n"),
    ).select(
        "tx_id",
        "is_out",
        *[f"{n}_{w}" for w in WINDOWS for n in _EVENT_VALUES],
        "prior_events",
        ((pl.col("timestamp") - pl.col("_first_ts")).dt.total_minutes()).alias("age_min"),
        ((pl.col("timestamp") - pl.col("_prev_same_dir_ts")).dt.total_minutes()).alias(
            "min_since_prev_same_dir"
        ),
        (pl.col("_cum_usd") / pl.col("_cum_n")).alias("mean_usd_same_dir"),
    )

    value_cols = [c for c in out.collect_schema().names() if c not in ("tx_id", "is_out")]
    sender = out.filter(pl.col("is_out")).select(
        "tx_id", *[pl.col(c).alias(f"snd_{c}") for c in value_cols]
    )
    receiver = out.filter(~pl.col("is_out")).select(
        "tx_id", *[pl.col(c).alias(f"rcv_{c}") for c in value_cols]
    )
    return sender.join(receiver, on="tx_id", how="inner")


def build_features(silver_tx: pl.LazyFrame) -> pl.LazyFrame:
    tx = silver_tx.select(
        "tx_id",
        "timestamp",
        "tx_date",
        "from_account_id",
        "to_account_id",
        "from_bank",
        "to_bank",
        "amount_paid",
        "amount_paid_usd",
        *CATEGORICAL,
        "is_cross_currency",
        "is_self_transfer",
        "is_laundering",
        "typology",
    )
    tx = _edge_features(tx)
    windows = _account_windows(tx)
    amount = pl.col("amount_paid_usd")

    return (
        tx.join(windows, on="tx_id", how="left")
        .with_columns(
            amount.log1p().alias("log_amount_usd"),
            (pl.col("amount_paid").cast(pl.Float64) % 100 == 0).alias("is_round_amount"),
            (pl.col("from_bank") == pl.col("to_bank")).alias("is_same_bank"),
            pl.col("timestamp").dt.hour().alias("hour"),
            pl.col("timestamp").dt.weekday().alias("weekday"),
            (amount / pl.col("snd_mean_usd_same_dir")).alias("snd_amount_vs_mean"),
            # layering: money received in the last 24h relative to what leaves now
            (pl.col("snd_in_usd_24h") / (amount + 1)).alias("snd_passthrough_24h"),
        )
        .drop("amount_paid", "from_bank", "to_bank")
    )


ID_COLUMNS = ["tx_id", "timestamp", "tx_date", "from_account_id", "to_account_id"]
LABEL_COLUMNS = ["is_laundering", "typology"]


def feature_columns(schema: pl.Schema | dict[str, pl.DataType]) -> list[str]:
    excluded = set(ID_COLUMNS) | set(LABEL_COLUMNS) | {"amount_paid_usd"}
    return [c for c in schema if c not in excluded]
