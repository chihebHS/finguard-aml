"""``finguard`` command line: platform bootstrap, health checks and ingestion."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable

from finguard.common.config import get_settings
from finguard.common.storage import ensure_containers, get_blob_service_client
from finguard.common.streaming import ensure_topics, kafka_config


def _bootstrap(_: argparse.Namespace) -> int:
    settings = get_settings()
    print(f"[finguard] environment: {settings.env}")

    created = ensure_containers(get_blob_service_client(settings), settings.storage.containers)
    print(f"[storage] containers ready: {settings.storage.containers} (created: {created})")

    topics = ensure_topics(settings)
    print(f"[streaming] topics ready: {settings.streaming.topics} (created: {topics})")
    return 0


def _doctor(_: argparse.Namespace) -> int:
    from confluent_kafka.admin import AdminClient

    settings = get_settings()
    ok = True
    try:
        names = [c.name for c in get_blob_service_client(settings).list_containers()]
        print(f"[ok] storage reachable, containers: {names}")
    except Exception as exc:
        ok = False
        print(f"[fail] storage: {exc}")
    try:
        meta = AdminClient(kafka_config(settings)).list_topics(timeout=10)
        print(f"[ok] streaming reachable, topics: {sorted(meta.topics)}")
    except Exception as exc:
        ok = False
        print(f"[fail] streaming: {exc}")
    return 0 if ok else 1


def _sample(args: argparse.Namespace) -> int:
    from finguard.ingestion.sample import write_sample

    path = write_sample(args.out, args.rows, args.seed, args.corrupt_rate)
    print(f"[sample] wrote {args.rows} rows to {path}")
    return 0


def _ingest_batch(args: argparse.Namespace) -> int:
    from finguard.ingestion.batch import ingest_file
    from finguard.quality.contract import ContractViolation

    try:
        r = ingest_file(get_settings(), args.path, chunk_rows=args.chunk_rows, force=args.force)
    except ContractViolation as exc:
        print(f"[ingest] REJECTED: {exc}")
        return 2
    print(
        f"[ingest] {r.status} batch={r.batch_id} total={r.rows_total} "
        f"valid={r.rows_valid} quarantined={r.rows_quarantined} {r.message}"
    )
    return 0


def _produce(args: argparse.Namespace) -> int:
    from finguard.ingestion.stream import produce_file

    sent = produce_file(get_settings(), args.path, limit=args.limit, rate=args.rate)
    print(f"[produce] sent {sent} messages")
    return 0


def _consume(args: argparse.Namespace) -> int:
    from finguard.ingestion.stream import consume_to_bronze

    r = consume_to_bronze(
        get_settings(),
        max_messages=args.max_messages,
        batch_size=args.batch_size,
        idle_timeout=args.idle_timeout,
    )
    print(
        f"[consume] messages={r.messages} micro_batches={r.micro_batches} "
        f"valid={r.rows_valid} quarantined={r.rows_quarantined}"
    )
    return 0


def _ingest_patterns(args: argparse.Namespace) -> int:
    from finguard.ingestion.patterns import ingest_patterns

    df = ingest_patterns(get_settings(), args.path)
    attempts = df["attempt_id"].n_unique()
    print(f"[patterns] {df.height} rows in {attempts} laundering attempts -> bronze")
    return 0


def _run_pipeline(_: argparse.Namespace) -> int:
    from finguard.processing.pipeline import DataQualityError, StepResult, run_all

    def report(name: str, r: StepResult) -> None:
        failed = [f"{c.name}({c.severity})" for c in r.checks if not c.passed]
        status = "FAILED " + ", ".join(failed) if failed else "all checks passed"
        print(
            f"[{name}] {r.rows:>9,} rows -> {r.layer}/{r.table} | {len(r.checks)} checks, {status}"
        )

    try:
        run_all(get_settings(), on_step=report)
    except DataQualityError as exc:
        print(f"[pipeline] STOPPED: {exc}")
        return 3
    return 0


def _train(_: argparse.Namespace) -> int:
    from finguard.models.train import train

    r = train(get_settings())
    m = r.metrics
    print(f"[train] run={r.run_id} model v{r.model_version} promoted={r.promoted}")
    for split in ("valid", "test", "baseline_test"):
        print(
            f"  {split:<14} PR-AUC={m[f'{split}_pr_auc']:.3f} ROC-AUC={m[f'{split}_roc_auc']:.3f} "
            f"recall@0.5%={m[f'{split}_recall_at_0.5pct']:.3f} "
            f"precision@0.5%={m[f'{split}_precision_at_0.5pct']:.3f} "
            f"daily-recall@0.5%={m[f'{split}_daily_recall_at_0.5pct']:.3f}"
        )
    print(r.typologies)
    print(r.importance.head(10))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="finguard")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bootstrap", help="create lake containers and topics")
    sub.add_parser("doctor", help="check connectivity to storage and streaming")

    p = sub.add_parser("sample", help="generate a synthetic AMLworld-format file")
    p.add_argument("--out", default="data/raw/sample_Trans.csv")
    p.add_argument("--rows", type=int, default=20_000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--corrupt-rate", type=float, default=0.002)

    p = sub.add_parser("ingest-batch", help="load a *_Trans.csv file into Bronze")
    p.add_argument("path")
    p.add_argument("--chunk-rows", type=int, default=500_000)
    p.add_argument("--force", action="store_true", help="replace an already ingested file")

    p = sub.add_parser("produce", help="replay a *_Trans.csv file into Kafka")
    p.add_argument("path")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--rate", type=float, default=0.0, help="messages/second, 0 = unlimited")

    p = sub.add_parser("consume", help="consume Kafka transactions into Bronze")
    p.add_argument("--max-messages", type=int, default=None)
    p.add_argument("--batch-size", type=int, default=5_000)
    p.add_argument("--idle-timeout", type=float, default=10.0)

    p = sub.add_parser("ingest-patterns", help="load a *_Patterns.txt file into Bronze")
    p.add_argument("path")

    sub.add_parser("run-pipeline", help="build Silver and Gold tables with quality checks")
    sub.add_parser("train", help="train, evaluate and register the scoring model (MLflow)")
    return parser


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "bootstrap": _bootstrap,
    "doctor": _doctor,
    "sample": _sample,
    "ingest-batch": _ingest_batch,
    "produce": _produce,
    "consume": _consume,
    "ingest-patterns": _ingest_patterns,
    "run-pipeline": _run_pipeline,
    "train": _train,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
