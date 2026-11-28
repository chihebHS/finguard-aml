"""FinGuard AML: transaction-monitoring data platform."""

import os

# MLflow prints an assistant hint on import; keep CLI output clean.
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

__version__ = "0.1.0"
