"""Blob / data lake client factory.

Locally we authenticate to Azurite with its public connection string. On Azure we
use ``DefaultAzureCredential`` (managed identity in the cloud, ``az login`` on a
laptop): no storage keys anywhere, access is granted through RBAC.
"""

from __future__ import annotations

from azure.core.exceptions import ResourceExistsError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient

from finguard.common.config import Settings


def get_blob_service_client(settings: Settings) -> BlobServiceClient:
    if settings.is_local:
        return BlobServiceClient.from_connection_string(
            settings.storage.connection_string.get_secret_value()
        )
    return BlobServiceClient(
        account_url=settings.storage.account_url,
        credential=DefaultAzureCredential(),
        # Robust on slow uplinks: 1 MiB blocks and generous socket timeouts.
        max_single_put_size=1024 * 1024,
        max_block_size=1024 * 1024,
        connection_timeout=600,
        read_timeout=600,
    )


def ensure_containers(client: BlobServiceClient, names: list[str]) -> list[str]:
    """Create missing containers; return the ones that were created."""
    created: list[str] = []
    for name in names:
        try:
            client.create_container(name)
            created.append(name)
        except ResourceExistsError:
            pass
    return created
