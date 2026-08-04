"""Typed structured Stata results."""

from importlib.resources import files

from .parser import ParsedResults, ResultValue, parse_result_stream

__all__ = ["ParsedResults", "ResultValue", "collector_source", "parse_result_stream"]


def collector_source() -> str:
    """Load the packaged Stata-side collector without assuming an install path."""
    return files(__package__).joinpath("collector.do").read_text(encoding="utf-8")
