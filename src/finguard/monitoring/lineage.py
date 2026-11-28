"""OpenLineage events for every pipeline step (viewed in Marquez locally).

Each step emits START then COMPLETE (or FAIL) with its input and output Delta tables,
the output schema, row count and data quality assertions. Lineage is best effort: if
the backend is down, the pipeline logs a warning and carries on.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

import polars as pl
from openlineage.client import OpenLineageClient
from openlineage.client.event_v2 import InputDataset, Job, OutputDataset, Run, RunEvent, RunState
from openlineage.client.facet_v2 import (
    data_quality_assertions_dataset,
    output_statistics_output_dataset,
    schema_dataset,
)
from openlineage.client.transport.http import HttpConfig, HttpTransport

from finguard.common.config import Settings
from finguard.quality.checks import CheckResult

log = logging.getLogger(__name__)
PRODUCER = "https://github.com/chihebHS/finguard-aml"

TableRef = tuple[str, str]  # (layer, table)


@dataclass
class _Output:
    df_schema: dict[str, str] = field(default_factory=dict)
    rows: int | None = None
    checks: list[CheckResult] = field(default_factory=list)


@dataclass
class LineageRun:
    outputs: dict[TableRef, _Output] = field(default_factory=dict)

    def record(self, ref: TableRef, df: pl.DataFrame, checks: Sequence[CheckResult] = ()) -> None:
        self.outputs[ref] = _Output(
            df_schema={name: str(dtype) for name, dtype in df.schema.items()},
            rows=df.height,
            checks=list(checks),
        )


class Lineage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.namespace = settings.lineage.namespace
        account = settings.storage.account_name or "devstoreaccount1"
        scheme = "az" if settings.is_local else "abfss"
        self.dataset_namespace = f"{scheme}://{account}"
        self.client: OpenLineageClient | None = None
        if settings.lineage.enabled:
            self.client = OpenLineageClient(
                transport=HttpTransport(HttpConfig(url=settings.lineage.url, timeout=5.0))
            )

    def _emit(self, event: RunEvent) -> None:
        if self.client is None:
            return
        try:
            self.client.emit(event)
        except Exception as exc:  # lineage must never break the pipeline
            log.warning("OpenLineage emit failed: %s", exc)

    def _dataset_name(self, ref: TableRef) -> str:
        return f"{ref[0]}/{self.settings.storage.lake_prefix}{ref[1]}"

    def _outputs(self, refs: Sequence[TableRef], run: LineageRun) -> list[OutputDataset]:
        datasets = []
        for ref in refs:
            out = run.outputs.get(ref)
            facets: dict[str, object] = {}
            output_facets: dict[str, object] = {}
            if out:
                facets["schema"] = schema_dataset.SchemaDatasetFacet(
                    fields=[
                        schema_dataset.SchemaDatasetFacetFields(name=n, type=t)
                        for n, t in out.df_schema.items()
                    ]
                )
                if out.checks:
                    facets["dataQualityAssertions"] = (
                        data_quality_assertions_dataset.DataQualityAssertionsDatasetFacet(
                            assertions=[
                                data_quality_assertions_dataset.Assertion(
                                    assertion=c.name, success=c.passed
                                )
                                for c in out.checks
                            ]
                        )
                    )
                output_facets["outputStatistics"] = (
                    output_statistics_output_dataset.OutputStatisticsOutputDatasetFacet(
                        rowCount=out.rows
                    )
                )
            datasets.append(
                OutputDataset(
                    namespace=self.dataset_namespace,
                    name=self._dataset_name(ref),
                    facets=facets,  # type: ignore[arg-type]
                    outputFacets=output_facets,  # type: ignore[arg-type]
                )
            )
        return datasets

    @contextmanager
    def run(
        self, job: str, inputs: Sequence[TableRef], outputs: Sequence[TableRef]
    ) -> Iterator[LineageRun]:
        run_id = str(uuid.uuid4())
        state = LineageRun()
        ins = [
            InputDataset(namespace=self.dataset_namespace, name=self._dataset_name(r))
            for r in inputs
        ]

        def event(kind: RunState, outs: list[OutputDataset]) -> RunEvent:
            return RunEvent(
                eventType=kind,
                eventTime=datetime.now(UTC).isoformat(),
                run=Run(runId=run_id),
                job=Job(namespace=self.namespace, name=job),
                producer=PRODUCER,
                inputs=ins,
                outputs=outs,
            )

        self._emit(event(RunState.START, []))
        try:
            yield state
        except Exception:
            self._emit(event(RunState.FAIL, []))
            raise
        self._emit(event(RunState.COMPLETE, self._outputs(outputs, state)))
