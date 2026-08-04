"""Typed serialization helpers for structured Stata results and promotions."""

from __future__ import annotations

from typing import cast

from stata_mcp.execution.session import PromotionResult
from stata_mcp.results.parser import MatrixCell, ResultValue


def result_payload(result: ResultValue) -> dict[str, object]:
    """Return a JSON-ready result while preserving namespace and value type."""
    value: object = result.value
    if result.type == "matrix":
        matrix = cast(tuple[tuple[MatrixCell, ...], ...], result.value)
        value = [list(row) for row in matrix]
    return {
        "namespace": result.namespace,
        "name": result.name,
        "type": result.type,
        "value": value,
        "row_names": result.row_names,
        "column_names": result.column_names,
    }


def promotion_payload(promotion: PromotionResult) -> dict[str, object]:
    """Expose clean-run evidence without upgrading exploratory session claims."""
    return {
        "run_id": str(promotion.run_id),
        "reproducible": promotion.reproducible,
        "error_code": promotion.error_code,
        "mismatches": [
            {
                "namespace": mismatch.result.namespace,
                "name": mismatch.result.name,
                "type": mismatch.result.type,
                "expected": mismatch.expected,
                "actual": mismatch.actual,
            }
            for mismatch in promotion.mismatches
        ],
    }
