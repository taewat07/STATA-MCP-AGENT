from __future__ import annotations

import pytest

from stata_mcp.results.parser import parse_result_stream


@pytest.mark.unit
def test_parser_preserves_r_scalar_type_and_namespace() -> None:
    parsed = parse_result_stream(
        'STATA_MCP_RESULT {"namespace":"r","name":"N","type":"scalar","value":42}\n'
    )

    assert parsed.values[0].namespace == "r"
    assert parsed.values[0].name == "N"
    assert parsed.values[0].type == "scalar"
    assert parsed.values[0].value == 42
    assert parsed.warnings == ()


@pytest.mark.unit
def test_parser_preserves_e_matrix_labels() -> None:
    parsed = parse_result_stream(
        "STATA_MCP_RESULT "
        '{"namespace":"e","name":"b","type":"matrix","value":[[1.5,-2]],'
        '"row_names":["outcome"],"column_names":["age","_cons"]}\n'
    )

    result = parsed.values[0]
    assert result.namespace == "e"
    assert result.value == ((1.5, -2.0),)
    assert result.row_names == ("outcome",)
    assert result.column_names == ("age", "_cons")


@pytest.mark.unit
def test_parser_preserves_s_macro_and_global_scalar() -> None:
    parsed = parse_result_stream(
        'STATA_MCP_RESULT {"namespace":"s","name":"vars","type":"macro",'
        '"value":"age bmi"}\n'
        'STATA_MCP_RESULT {"namespace":"global","name":"alpha","type":"scalar",'
        '"value":0.05}\n'
    )

    assert [(item.namespace, item.type, item.value) for item in parsed.values] == [
        ("s", "macro", "age bmi"),
        ("global", "scalar", 0.05),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        '{"namespace":"x","name":"N","type":"scalar","value":1}',
        '{"namespace":"r","name":"N","type":"unknown","value":1}',
        '{"namespace":"r","name":"N","type":"scalar","value":"one"}',
        '{"namespace":"e","name":"b","type":"matrix","value":[[1],[2,3]]}',
        '{"namespace":"r","name":"N","type":"scalar","value":1,"extra":true}',
        "not-json",
    ],
)
def test_parser_rejects_malformed_or_untyped_records(payload: str) -> None:
    parsed = parse_result_stream(f"STATA_MCP_RESULT {payload}\n")

    assert parsed.values == ()
    assert parsed.warnings == ("MALFORMED_STRUCTURED_RESULT",)
