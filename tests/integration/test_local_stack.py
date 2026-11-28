"""Round-trip tests against the local Docker stack (docker compose up -d --wait)."""

import json
import socket
import uuid

import pytest
from confluent_kafka import Consumer, Producer

from finguard.common.config import Settings
from finguard.common.storage import ensure_containers, get_blob_service_client
from finguard.common.streaming import ensure_topics, kafka_config

pytestmark = pytest.mark.integration


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="module")
def settings() -> Settings:
    if not (_port_open(10000) and _port_open(19092)):
        pytest.skip("local stack not running: docker compose -f docker/compose.yaml up -d --wait")
    return Settings(env="local")


def test_blob_round_trip(settings: Settings) -> None:
    client = get_blob_service_client(settings)
    ensure_containers(client, settings.storage.containers)
    blob = client.get_blob_client("landing", f"_tests/{uuid.uuid4()}.json")
    blob.upload_blob(b'{"ok": true}')
    try:
        assert json.loads(blob.download_blob().readall()) == {"ok": True}
    finally:
        blob.delete_blob()


def test_kafka_round_trip(settings: Settings) -> None:
    ensure_topics(settings)
    topic = settings.streaming.transactions_topic
    key = str(uuid.uuid4())

    producer = Producer(kafka_config(settings))
    producer.produce(topic, key=key, value=b'{"amount": 42}')
    assert producer.flush(10) == 0

    consumer = Consumer(
        {**kafka_config(settings), "group.id": f"test-{key}", "auto.offset.reset": "earliest"}
    )
    consumer.subscribe([topic])
    try:
        for _ in range(30):
            msg = consumer.poll(1.0)
            if msg is not None and not msg.error() and msg.key() == key.encode():
                assert json.loads(msg.value()) == {"amount": 42}
                return
        pytest.fail("message not consumed within 30s")
    finally:
        consumer.close()
