from table_stats_tool.aggregation import execute_rule, validate_rule
from table_stats_tool.models import (
    AggregationMetric,
    ConfirmedRule,
    DerivedField,
    FieldMapping,
    FilterCondition,
)


def test_execute_rule_groups_shipped_orders_and_computes_pairs_and_amount():
    data = [
        {
            "订单状态": "已发货",
            "退回状态": "未退回",
            "商家编码": "M1",
            "商品名称": "跑鞋A",
            "商品规格": "10双/箱",
            "商品数量": 3,
            "商家实收": 120.5,
        },
        {
            "订单状态": "待发货",
            "退回状态": "未退回",
            "商家编码": "M1",
            "商品名称": "跑鞋A",
            "商品规格": "10双/箱",
            "商品数量": 4,
            "商家实收": 99.0,
        },
        {
            "订单状态": "已发货",
            "退回状态": "已退回",
            "商家编码": "M1",
            "商品名称": "跑鞋A",
            "商品规格": "10双/箱",
            "商品数量": 1,
            "商家实收": 40.0,
        },
        {
            "订单状态": "已发货",
            "退回状态": "未退回",
            "商家编码": "M2",
            "商品名称": "凉鞋B",
            "商品规格": "6双",
            "商品数量": 2,
            "商家实收": 55.0,
        },
    ]

    rule = ConfirmedRule(
        natural_language_request="统计已发货销售情况",
        field_mappings=[
            FieldMapping(logical_name="订单状态", source_column="订单状态", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商家编码", source_column="商家编码", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商品", source_column="商品名称", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商品规格", source_column="商品规格", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商品数量", source_column="商品数量", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商家实收", source_column="商家实收", confidence=1.0, confirmed=True),
        ],
        filters=[FilterCondition(field="订单状态", operator="equals", value="已发货")],
        group_by=["商家编码", "商品"],
        derived_fields=[
            DerivedField(
                name="销售双数",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "商品规格"},
                    {"type": "field", "field": "商品数量"},
                ],
            )
        ],
        aggregations=[
            AggregationMetric(name="销售双数", field="销售双数", operation="sum"),
            AggregationMetric(name="销售额", field="商家实收", operation="sum"),
        ],
        requires_confirmation=False,
    )

    result = execute_rule(data, rule)

    assert result.summary_rows == [
        {"商家编码": "M1", "商品": "跑鞋A", "销售双数": 40.0, "销售额": 160.5},
        {"商家编码": "M2", "商品": "凉鞋B", "销售双数": 12.0, "销售额": 55.0},
    ]
    assert [row["__matched__"] for row in result.validation_rows] == [True, False, True, True]
    assert result.stats["matched_rows"] == 3
    assert result.stats["filtered_out_rows"] == 1


def test_validate_rule_reports_blocking_errors_for_missing_fields():
    data = [{"订单状态": "已发货", "商品名称": "袜子"}]
    rule = ConfirmedRule(
        natural_language_request="测试缺字段",
        field_mappings=[
            FieldMapping(logical_name="订单状态", source_column="订单状态", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商品", source_column="商品名称", confidence=1.0, confirmed=True),
        ],
        filters=[FilterCondition(field="订单状态", operator="equals", value="已发货")],
        group_by=["商品"],
        derived_fields=[],
        aggregations=[AggregationMetric(name="销售额", field="商家实收", operation="sum")],
        requires_confirmation=False,
    )

    report = validate_rule(data, rule)

    assert "聚合字段未映射：商家实收" in report.blocking_errors
    assert report.summary_preview == []


def test_validate_rule_warns_on_zero_matches_and_extract_failures():
    data = [
        {"分组": "A", "规格文本": "无法识别", "数量": 2, "金额": 12},
        {"分组": "B", "规格文本": "无数量", "数量": 1, "金额": 30},
    ]
    rule = ConfirmedRule(
        natural_language_request="测试提取失败",
        field_mappings=[
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="数量", source_column="数量", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="金额", source_column="金额", confidence=1.0, confirmed=True),
        ],
        filters=[FilterCondition(field="分组", operator="contains", value="Z")],
        group_by=["分组"],
        derived_fields=[
            DerivedField(
                name="提取数量",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "规格文本"},
                    {"type": "field", "field": "数量"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="金额合计", field="金额", operation="sum")],
        requires_confirmation=False,
    )

    report = validate_rule(data, rule)

    assert "筛选后没有命中任何数据，请检查筛选条件。" in report.warnings
    assert any("提取数字成功率较低" in warning for warning in report.warnings)
    assert report.stats.matched_rows == 0
    assert report.derived_field_samples[0]["提取方式"] == "规格文本: 未识别；数量: 原始字段"


def test_execute_rule_normalizes_floating_point_artifacts_in_summary():
    data = [
        {"分组": "A", "金额": 0.1},
        {"分组": "A", "金额": 0.2},
    ]
    rule = ConfirmedRule(
        natural_language_request="测试浮点汇总",
        field_mappings=[
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="金额", source_column="金额", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[],
        aggregations=[AggregationMetric(name="实收金额", field="金额", operation="sum")],
        requires_confirmation=False,
    )

    result = execute_rule(data, rule)

    assert result.summary_rows == [{"分组": "A", "实收金额": 0.3}]


def test_execute_rule_preserves_decimal_precision_beyond_display_rounding():
    data = [
        {"分组": "A", "金额": 0.123456789123},
        {"分组": "A", "金额": 0.000000000001},
    ]
    rule = ConfirmedRule(
        natural_language_request="测试十进制精度",
        field_mappings=[
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="金额", source_column="金额", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[],
        aggregations=[AggregationMetric(name="实收金额", field="金额", operation="sum")],
        requires_confirmation=False,
    )

    result = execute_rule(data, rule)

    assert result.summary_rows == [{"分组": "A", "实收金额": 0.123456789124}]


def test_validate_rule_explains_all_operands_in_one_derived_row():
    data = [
        {"规格文本": "12双装", "数量值": 3, "分组": "A"},
    ]
    rule = ConfirmedRule(
        natural_language_request="测试派生字段解释",
        field_mappings=[
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="数量值", source_column="数量值", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[
            DerivedField(
                name="双数",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "规格文本"},
                    {"type": "field", "field": "数量值"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="双数", field="双数", operation="sum")],
        requires_confirmation=False,
    )

    report = validate_rule(data, rule)

    assert report.derived_field_samples[0]["派生字段"] == "双数"
    assert report.derived_field_samples[0]["来源字段"] == "规格文本 × 数量值"
    assert report.derived_field_samples[0]["原始值"] == "规格文本=12双装；数量值=3"
    assert report.derived_field_samples[0]["提取结果"] == "规格文本=12；数量值=3"
    assert report.derived_field_samples[0]["提取方式"] == "规格文本: 数量单位；数量值: 原始字段"
    assert report.derived_field_samples[0]["计算表达式"] == "12 × 3"
    assert report.derived_field_samples[0]["计算结果"] == 36


def test_execute_rule_supports_compound_pair_sum_for_spec_quantity_profile():
    data = [
        {"规格文本": "2双+3双+4双", "数量值": 2, "分组": "A"},
        {"规格文本": "二双+三双+四双", "数量值": 1, "分组": "A"},
    ]
    rule = ConfirmedRule(
        natural_language_request="测试复合双数求和",
        field_mappings=[
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="数量值", source_column="数量值", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[
            DerivedField(
                name="双数",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "规格文本", "parser_profile": "spec_quantity", "target_unit": "双"},
                    {"type": "field", "field": "数量值"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="双数", field="双数", operation="sum")],
        requires_confirmation=False,
    )

    result = execute_rule(data, rule)

    assert result.summary_rows == [{"分组": "A", "双数": 27}]


def test_validate_rule_reports_low_confidence_spec_parse_issue_for_weak_pair_format():
    data = [{"规格文本": "2*双", "数量值": 3, "分组": "A"}]
    rule = ConfirmedRule(
        natural_language_request="测试低置信双数提取",
        field_mappings=[
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="数量值", source_column="数量值", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[
            DerivedField(
                name="双数",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "规格文本", "parser_profile": "spec_quantity", "target_unit": "双"},
                    {"type": "field", "field": "数量值"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="双数", field="双数", operation="sum")],
        requires_confirmation=False,
    )

    report = validate_rule(data, rule)

    assert report.summary_preview == [{"分组": "A", "双数": 6}]
    assert any("低置信" in warning for warning in report.warnings)
    assert [issue.model_dump() for issue in report.spec_parse_issues] == [
        {
            "raw_text": "2*双",
            "normalized_text": "2*双",
            "target_unit": "双",
            "resolved_value": 2,
            "confidence": "low",
            "method": "weak_unit",
            "occurrence_count": 1,
            "sample_rows": [{"规格文本": "2*双", "数量值": 3, "分组": "A"}],
            "ai_suggestion": None,
            "ai_status": "not_attempted",
            "ai_message": None,
            "requires_confirmation": True,
        }
    ]


def test_validate_rule_reports_unresolved_pair_format_without_guessing_high_confidence():
    data = [{"规格文本": "双2", "数量值": 3, "分组": "A"}]
    rule = ConfirmedRule(
        natural_language_request="测试乱序双数格式",
        field_mappings=[
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="数量值", source_column="数量值", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="分组", source_column="分组", confidence=1.0, confirmed=True),
        ],
        filters=[],
        group_by=["分组"],
        derived_fields=[
            DerivedField(
                name="双数",
                operation="multiply",
                operands=[
                    {"type": "extract_number", "field": "规格文本", "parser_profile": "spec_quantity", "target_unit": "双"},
                    {"type": "field", "field": "数量值"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="双数", field="双数", operation="sum")],
        requires_confirmation=False,
    )

    report = validate_rule(data, rule)

    assert report.summary_preview == [{"分组": "A", "双数": 0}]
    assert report.spec_parse_issues[0].confidence == "none"
    assert report.spec_parse_issues[0].method == "unresolved"
    assert report.derived_field_samples[0]["提取方式"] == "规格文本: 未识别；数量值: 原始字段"
