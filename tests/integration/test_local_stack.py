"""Round-trip tests against the local Docker stack (docker compose up -d --wait)."""

import json
import uuid

import pytest
from confluent_kafka import Consumer, Producer

from finguard.common.config import Settings
from finguard.common.storage import get_blob_service_client
from finguard.common.streaming import kafka_config

pytestmark = pytest.mark.integration


def test_blob_round_trip(settings: Settings) -> None:
    client = get_blob_service_client(settings)
    blob = client.get_blob_client("landing", f"_tests/{uuid.uuid4()}.json")
    blob.upload_blob(b'{"ok": true}')
    try:
        assert json.loads(blob.download_blob().readall()) == {"ok": True}
    finally:
        blob.delete_blob()


def test_kafka_round_trip(settings: Settings) -> None:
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
