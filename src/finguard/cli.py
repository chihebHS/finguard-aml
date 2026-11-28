"""``finguard`` command line: platform bootstrap and health checks."""

from __future__ import annotations

import argparse
import sys

from finguard.common.config import get_settings
from finguard.common.storage import ensure_containers, get_blob_service_client
from finguard.common.streaming import ensure_topics, kafka_config


def _bootstrap() -> int:
    settings = get_settings()
    print(f"[finguard] environment: {settings.env}")

    created = ensure_containers(get_blob_service_client(settings), settings.storage.containers)
    print(f"[storage] containers ready: {settings.storage.containers} (created: {created})")

    topics = ensure_topics(settings)
    print(f"[streaming] topics ready: {settings.streaming.topics} (created: {topics})")
    return 0


def _doctor() -> int:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finguard")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bootstrap", help="create lake containers and topics")
    sub.add_parser("doctor", help="check connectivity to storage and streaming")
    args = parser.parse_args(argv)
    return {"bootstrap": _bootstrap, "doctor": _doctor}[args.command]()


if __name__ == "__main__":
    sys.exit(main())
