import socket
import uuid
from collections.abc import Iterator

import pytest
from confluent_kafka.admin import AdminClient

from finguard.common.config import Settings, StorageSettings, StreamingSettings
from finguard.common.storage import ensure_containers, get_blob_service_client
from finguard.common.streaming import ensure_topics, kafka_config


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture
def settings() -> Iterator[Settings]:
    """Local settings isolated per test: own lake prefix and own Kafka topics."""
    if not (_port_open(10000) and _port_open(19092)):
        pytest.skip("local stack not running: docker compose -f docker/compose.yaml up -d --wait")
    run = uuid.uuid4().hex[:8]
    s = Settings(
        env="local",
        storage=StorageSettings(lake_prefix=f"_test/{run}/"),
        streaming=StreamingSettings(
            transactions_topic=f"test.{run}.transactions",
            alerts_topic=f"test.{run}.alerts",
            partitions=1,
        ),
    )
    client = get_blob_service_client(s)
    ensure_containers(client, s.storage.containers)
    ensure_topics(s)
    yield s

    for container in s.storage.containers:
        cc = client.get_container_client(container)
        for blob in cc.list_blobs(name_starts_with=s.storage.lake_prefix):
            cc.delete_blob(blob.name)
    # delete_topics is asynchronous: wait, or topics leak and exhaust Redpanda's memory
    admin = AdminClient(kafka_config(s))  # keep a reference until the futures resolve
    for future in admin.delete_topics(s.streaming.topics).values():
        future.result(timeout=30)
