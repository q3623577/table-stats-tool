from decimal import Decimal

from table_stats_tool.spec_parsing import parse_spec_quantity


def test_parse_spec_quantity_ignores_price_prefix_and_size_range():
    result = parse_spec_quantity(
        "4.4 白色+奶白=4双混色装.*甜系氛围（均码35-41）",
        "双",
    )

    assert result.confidence == "high"
    assert result.method == "unit_single"
    assert result.value == Decimal("4")
    assert result.matched_fragments == ["4双"]


def test_parse_spec_quantity_treats_hyphen_before_pair_count_as_separator():
    result = parse_spec_quantity(
        "5.4 基础百搭单色【白色】-5双装",
        "双",
    )

    assert result.confidence == "high"
    assert result.method == "unit_single"
    assert result.value == Decimal("5")
    assert result.matched_fragments == ["5双装"]


def test_parse_spec_quantity_keeps_assignment_style_pair_count_positive():
    result = parse_spec_quantity(
        "8.8 -=7双",
        "双",
    )

    assert result.confidence == "high"
    assert result.method == "unit_single"
    assert result.value == Decimal("7")
    assert result.matched_fragments == ["7双"]
