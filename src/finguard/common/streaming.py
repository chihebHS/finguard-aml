"""Kafka client configuration shared by producers, consumers and admin tasks.

The same ``confluent-kafka`` code talks to Redpanda locally and to the Azure Event
Hubs Kafka endpoint in the cloud; only this configuration dict changes.
"""

from __future__ import annotations

from typing import Any

from confluent_kafka.admin import AdminClient, NewTopic  # type: ignore[attr-defined]

from finguard.common.config import Settings


def kafka_config(settings: Settings, client_id: str = "finguard") -> dict[str, Any]:
    s = settings.streaming
    if settings.is_local:
        return {"bootstrap.servers": s.bootstrap_servers, "client.id": client_id}

    if not (s.eventhubs_namespace and s.eventhubs_connection_string):
        raise ValueError("Event Hubs namespace and connection string are required on Azure")
    return {
        "bootstrap.servers": f"{s.eventhubs_namespace}.servicebus.windows.net:9093",
        "client.id": client_id,
        "security.protocol": "SASL_SSL",
        "sasl.mechanism": "PLAIN",
        "sasl.username": "$ConnectionString",
        "sasl.password": s.eventhubs_connection_string.get_secret_value(),
    }


def ensure_topics(settings: Settings, timeout: float = 15.0) -> list[str]:
    """Create missing topics locally. On Azure, event hubs are owned by Terraform."""
    if not settings.is_local:
        return []

    admin = AdminClient(kafka_config(settings, client_id="finguard-admin"))
    existing = set(admin.list_topics(timeout=timeout).topics)
    missing = [t for t in settings.streaming.topics if t not in existing]
    if not missing:
        return []

    futures = admin.create_topics(
        [NewTopic(t, num_partitions=settings.streaming.partitions) for t in missing]
    )
    for future in futures.values():
        future.result(timeout=timeout)
    return missing
