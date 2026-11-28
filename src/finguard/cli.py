"""``finguard`` command line: platform bootstrap, health checks and ingestion."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import date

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


def _days(args: argparse.Namespace) -> list[date]:
    """The requested day, or every scorable day (train start -> test end)."""
    from finguard.models.train import SPLITS
    from finguard.serving.scoring import scored_days

    if args.date:
        return [date.fromisoformat(args.date)]
    first, last = SPLITS["train"][0], SPLITS["test"][1]
    return [d for d in scored_days(get_settings()) if first <= d <= last]


def _score(args: argparse.Namespace) -> int:
    from finguard.serving.model import ScoringModel
    from finguard.serving.scoring import score_day

    settings = get_settings()
    model = ScoringModel.load(settings)
    print(f"[score] model {model.name} v{model.version} (champion)")
    for day in _days(args):
        r = score_day(settings, day, model, publish=not args.no_publish)
        fixed = (
            f"{r.fixed_threshold_alert_rate:.2%}"
            if r.fixed_threshold_alert_rate is not None
            else "n/a"
        )
        print(
            f"  {day} {r.transactions:>9,} tx -> {r.alerts:>5,} alerts "
            f"(min score {r.min_alert_score:.4f}; fixed threshold would alert {fixed})"
        )
    return 0


def _monitor(args: argparse.Namespace) -> int:
    from finguard.monitoring.drift import monitor_day
    from finguard.serving.model import ScoringModel

    settings = get_settings()
    features = ScoringModel.load(settings).features
    for day in _days(args):
        m = monitor_day(settings, day, features)
        top = ", ".join(f"{f['feature']}={f['psi']:.2f}" for f in m.top_features[:3])
        prec = f"{m.alert_precision:.1%}" if m.alert_precision is not None else "n/a"
        rec = f"{m.recall:.1%}" if m.recall is not None else "n/a"
        print(
            f"  {day} [{m.status:^5}] score PSI={m.score_psi:.3f} tail={m.tail_rate:.2%} "
            f"drifted={m.drifted_features:>2} precision={prec} recall={rec} | {top}"
        )
    return 0


def _export_model(args: argparse.Namespace) -> int:
    from finguard.serving.model import ScoringModel

    settings = get_settings()
    model = (
        ScoringModel.from_location(settings, args.from_dir)
        if args.from_dir
        else ScoringModel.load(settings, alias=args.alias)
    )
    out = model.publish(settings, args.out)
    print(f"[export] {model.name} v{model.version} ({args.alias}) -> {out}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("finguard.serving.api:app", host=args.host, port=args.port, proxy_headers=True)
    return 0


def _sar_draft(args: argparse.Namespace) -> int:
    from finguard.copilot.draft import TemplateDrafter
    from finguard.copilot.graph import reidentified, run_copilot

    settings = get_settings()
    r = run_copilot(settings, args.alert_id, TemplateDrafter() if args.template else None)
    print(f"[copilot] {r.drafter} valid={r.valid} attempts={r.attempts} {r.seconds:.1f}s")
    if r.issues:
        print(f"  issues: {r.issues}")
    print(json.dumps(reidentified(r), indent=2))
    return 0 if r.valid else 4


def _copilot_eval(args: argparse.Namespace) -> int:
    from finguard.copilot.draft import Drafter, LlmDrafter, TemplateDrafter
    from finguard.copilot.evaluation import evaluate_copilot, golden_set

    settings = get_settings()
    cases = golden_set(settings, per_typology=args.per_typology, benign=args.benign, seed=args.seed)
    print(f"[eval] golden set: {len(cases)} alerts")
    drafters: list[Drafter] = [] if args.llm_only else [TemplateDrafter()]
    if settings.copilot.enabled and not args.template_only:
        drafters.append(LlmDrafter(settings.copilot))
    cache: dict = {}  # type: ignore[type-arg]
    for drafter in drafters:
        _, m = evaluate_copilot(
            settings, drafter, cases, use_judge=not args.no_judge, case_cache=cache
        )
        print(f"  {drafter.name}")
        for k, v in m.items():
            print(f"    {k:<28} {v:.3f}")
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

    for name, text in (("score", "score a day and raise alerts"), ("monitor", "drift report")):
        p = sub.add_parser(name, help=f"{text} (all scored days by default)")
        p.add_argument("--date", help="YYYY-MM-DD")
        if name == "score":
            p.add_argument("--no-publish", action="store_true", help="do not send to Kafka")

    p = sub.add_parser("sar-draft", help="draft a SAR narrative for one alert")
    p.add_argument("alert_id")
    p.add_argument("--template", action="store_true", help="use the deterministic drafter")

    p = sub.add_parser("copilot-eval", help="evaluate the SAR copilot on a golden set")
    p.add_argument("--per-typology", type=int, default=2)
    p.add_argument("--benign", type=int, default=8)
    p.add_argument("--template-only", action="store_true")
    p.add_argument("--llm-only", action="store_true")
    p.add_argument("--seed", type=int, default=42, help="golden set sample (42 = dev set)")
    p.add_argument("--no-judge", action="store_true")

    p = sub.add_parser("export-model", help="export the registered model for deployment")
    p.add_argument("--alias", default="champion")
    p.add_argument("--out", default="az://models/champion", help="az://container/prefix or dir")
    p.add_argument("--from-dir", help="publish an already exported model directory instead")

    p = sub.add_parser("serve", help="run the alert API (FastAPI)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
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
    "score": _score,
    "monitor": _monitor,
    "serve": _serve,
    "export-model": _export_model,
    "sar-draft": _sar_draft,
    "copilot-eval": _copilot_eval,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
