"""Streaming channel: replay transactions into Kafka, consume them into Bronze.

Producer: reads an AMLworld file and publishes one JSON message per transaction,
keyed by the source account so each account's payments stay ordered in a partition.

Consumer: micro-batches messages, enforces the same data contract as the batch
channel, lands rows in Bronze and only then commits offsets (at-least-once).
Replays produce the same ``_tx_id``, which Silver uses to deduplicate.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
from confluent_kafka import Consumer, KafkaError, Producer

from finguard.common.config import Settings
from finguard.common.streaming import kafka_config
from finguard.ingestion.batch import scan_transactions
from finguard.ingestion.bronze import IngestionReport, validate_and_land, with_metadata, write_log
from finguard.quality.contract import DataContract


def produce_file(
    settings: Settings,
    path: str | Path,
    limit: int | None = None,
    rate: float = 0.0,
    contract: DataContract | None = None,
) -> int:
    """Publish rows of ``path``; ``rate`` = messages per second (0 = as fast as possible)."""
    contract = contract or DataContract.named("transactions_raw")
    lf = scan_transactions(Path(path), contract)
    if limit:
        lf = lf.head(limit)

    producer = Producer({**kafka_config(settings, "finguard-producer"), "linger.ms": 50})
    topic = settings.streaming.transactions_topic
    sent, started = 0, time.monotonic()

    for chunk in lf.collect_batches(chunk_size=50_000):
        for row in chunk.iter_rows(named=True):
            value = json.dumps(row, separators=(",", ":"))
            while True:
                try:
                    producer.produce(topic, key=row["from_account"] or "", value=value)
                    break
                except BufferError:
                    producer.poll(0.5)
            producer.poll(0)
            sent += 1
            if rate > 0:
                ahead = sent / rate - (time.monotonic() - started)
                if ahead > 0:
                    time.sleep(ahead)

    if producer.flush(30) > 0:
        raise RuntimeError("some messages were not delivered within 30s")
    return sent


@dataclass
class ConsumeReport:
    messages: int = 0
    micro_batches: int = 0
    rows_valid: int = 0
    rows_quarantined: int = 0


def _record(msg_value: bytes | None, columns: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(msg_value or b"")
        if not isinstance(payload, dict):
            raise ValueError("not an object")
    except ValueError:
        payload = {}
    record: dict[str, Any] = {
        c: (None if payload.get(c) is None else str(payload[c])) for c in columns
    }
    record["_source"] = str(payload.get("_source") or "unknown")
    seq = payload.get("_source_seq")
    record["_source_seq"] = int(seq) if isinstance(seq, int | str) and str(seq).isdigit() else 0
    return record


def consume_to_bronze(
    settings: Settings,
    max_messages: int | None = None,
    batch_size: int = 5_000,
    idle_timeout: float = 10.0,
    flush_interval: float = 5.0,
    group_id: str = "finguard-bronze",
    contract: DataContract | None = None,
) -> ConsumeReport:
    """Run until ``max_messages`` are consumed or no message arrives for ``idle_timeout``."""
    contract = contract or DataContract.named("transactions_raw")
    consumer = Consumer(
        {
            **kafka_config(settings, "finguard-bronze-consumer"),
            "group.id": group_id,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe([settings.streaming.transactions_topic])
    report = ConsumeReport()
    buffer: list[dict[str, Any]] = []
    last_message = last_flush = time.monotonic()
    schema: dict[str, pl.DataType] = {
        **contract.string_schema,
        "_source": pl.String(),
        "_source_seq": pl.Int64(),
    }

    def flush() -> None:
        nonlocal last_flush
        if buffer:
            batch_id = f"stream-{uuid.uuid4().hex[:12]}"
            log = IngestionReport(
                batch_id=batch_id,
                channel="stream",
                source=settings.streaming.transactions_topic,
                contract_id=contract.id,
                contract_version=contract.version,
            )
            df = with_metadata(
                pl.DataFrame(buffer, schema=schema),
                batch_id=batch_id,
                channel="stream",
                contract=contract,
            )
            result = validate_and_land(settings, df, contract, log)
            log.status = "succeeded"
            write_log(settings, log)
            consumer.commit(asynchronous=False)  # offsets only after Bronze write
            report.micro_batches += 1
            report.rows_valid += result.valid.height
            report.rows_quarantined += result.quarantine.height
            buffer.clear()
        last_flush = time.monotonic()

    try:
        while max_messages is None or report.messages < max_messages:
            msg = consumer.poll(1.0)
            now = time.monotonic()
            if msg is None:
                if now - last_flush >= flush_interval:
                    flush()
                if now - last_message >= idle_timeout:
                    break
                continue
            error = msg.error()
            if error is not None:
                if error.code() == KafkaError._PARTITION_EOF:
                    continue
                raise RuntimeError(error)
            last_message = now
            buffer.append(_record(msg.value(), contract.columns))
            report.messages += 1
            if len(buffer) >= batch_size or now - last_flush >= flush_interval:
                flush()
        flush()
    finally:
        consumer.close()
    return report
