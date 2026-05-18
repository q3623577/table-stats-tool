from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from table_stats_tool.models import (
    AggregationMetric,
    ConfirmedRule,
    DerivedField,
    FieldMapping,
    FilterCondition,
    OperandSpec,
    RuleValidationResponse,
    ValidationStats,
)


@dataclass
class AggregationResult:
    summary_rows: list[dict[str, Any]]
    validation_rows: list[dict[str, Any]]
    explanation_rows: list[dict[str, Any]]
    stats: dict[str, Any]


@dataclass
class _ResolvedOperand:
    value: Decimal
    kind: str
    label: str
    method: str | None = None
    raw_value: Any = None
    success: bool | None = None


@dataclass
class _RuleExecutionArtifacts:
    summary_rows: list[dict[str, Any]]
    validation_rows: list[dict[str, Any]]
    derived_samples: list[dict[str, Any]]
    explanation_rows: list[dict[str, Any]]
    stats: dict[str, Any]
    referenced_missing_fields: set[str]


def execute_rule(rows: list[dict[str, Any]], rule: ConfirmedRule) -> AggregationResult:
    report = validate_rule(rows, rule)
    if report.blocking_errors:
        raise ValueError("; ".join(report.blocking_errors))

    artifacts = _materialize_rule(rows, rule)
    return AggregationResult(
        summary_rows=artifacts.summary_rows,
        validation_rows=artifacts.validation_rows,
        explanation_rows=artifacts.explanation_rows,
        stats=artifacts.stats,
    )


def validate_rule(rows: list[dict[str, Any]], rule: ConfirmedRule) -> RuleValidationResponse:
    blocking_errors: list[str] = []
    warnings: list[str] = []

    unconfirmed = [mapping.logical_name for mapping in rule.field_mappings if not mapping.confirmed]
    if unconfirmed:
        blocking_errors.append(f"以下字段映射尚未确认：{', '.join(unconfirmed)}")

    missing_source_columns = _find_missing_source_columns(rows, rule.field_mappings)
    for source_column in missing_source_columns:
        blocking_errors.append(f"源字段不存在：{source_column}")

    artifacts = _materialize_rule(rows, rule)

    for field_name in sorted(artifacts.referenced_missing_fields):
        blocking_errors.append(f"聚合字段未映射：{field_name}")

    if artifacts.stats["matched_rows"] == 0:
        warnings.append("筛选后没有命中任何数据，请检查筛选条件。")

    if artifacts.stats["group_count"] <= 1 and artifacts.stats["matched_rows"] > 0:
        warnings.append("当前结果只有 1 个分组，请确认分组字段是否合理。")

    attempts = artifacts.stats["extract_number_attempts"]
    failures = artifacts.stats["extract_number_failures"]
    if attempts > 0 and failures / attempts >= 0.4:
        warnings.append(f"提取数字成功率较低：{attempts - failures}/{attempts} 成功。")

    for metric in rule.aggregations:
        if metric.operation.strip().lower() == "sum":
            values = [row.get(metric.name, 0) for row in artifacts.summary_rows]
            if artifacts.stats["matched_rows"] > 0 and all(_to_decimal(value) == 0 for value in values):
                warnings.append(f"聚合结果“{metric.name}”全部为 0，请检查字段映射或计算规则。")

    return RuleValidationResponse(
        blocking_errors=blocking_errors,
        warnings=warnings,
        preview_rows=[row for row in artifacts.validation_rows if row.get("__matched__")][:5] if not blocking_errors else [],
        derived_field_samples=artifacts.derived_samples[:8],
        summary_preview=artifacts.summary_rows[:5] if not blocking_errors else [],
        stats=ValidationStats.model_validate(artifacts.stats),
    )


def _materialize_rule(rows: list[dict[str, Any]], rule: ConfirmedRule) -> _RuleExecutionArtifacts:
    mapping_by_logical = {mapping.logical_name: mapping.source_column for mapping in rule.field_mappings if mapping.source_column}
    known_fields = set(mapping_by_logical)
    referenced_missing_fields = _find_missing_referenced_fields(rule, known_fields)

    validation_rows: list[dict[str, Any]] = []
    derived_samples: list[dict[str, Any]] = []
    explanation_rows: list[dict[str, Any]] = []
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    distinct_trackers: dict[tuple[tuple[Any, ...], str], set[Any]] = {}
    extract_attempts = 0
    extract_failures = 0
    matched_rows = 0

    for row in rows:
        logical_row = _build_logical_row(row, mapping_by_logical)
        row_explanations: list[dict[str, Any]] = []

        for derived_field in rule.derived_fields:
            value, explanation, resolved_operands = _evaluate_derived_field(logical_row, derived_field)
            logical_row[derived_field.name] = value
            row_explanations.extend(explanation)
            for operand in resolved_operands:
                if operand.kind == "extract_number":
                    extract_attempts += 1
                    if not operand.success:
                        extract_failures += 1

        matched = all(_matches_filter(logical_row, condition) for condition in rule.filters)
        validation_rows.append(_build_validation_row(row, logical_row, matched))
        explanation_rows.extend(row_explanations)

        if row_explanations and len(derived_samples) < 20:
            derived_samples.extend(row_explanations)

        if not matched:
            continue

        matched_rows += 1
        group_key = tuple(logical_row.get(field) for field in rule.group_by)
        group_record = grouped.setdefault(group_key, {field: logical_row.get(field) for field in rule.group_by})

        for metric in rule.aggregations:
            _apply_aggregation_metric(group_record, distinct_trackers, group_key, logical_row, metric)

    summary_rows = _serialize_rows_for_output(list(grouped.values()))
    summary_rows.sort(key=lambda item: tuple(str(item.get(field, "")) for field in rule.group_by))
    total_rows = len(rows)

    return _RuleExecutionArtifacts(
        summary_rows=summary_rows,
        validation_rows=_serialize_rows_for_output(validation_rows),
        derived_samples=_serialize_rows_for_output(derived_samples),
        explanation_rows=_serialize_rows_for_output(
            explanation_rows or _build_stats_only_explanations(total_rows, matched_rows, extract_attempts, extract_failures, len(summary_rows))
        ),
        stats={
            "total_rows": total_rows,
            "matched_rows": matched_rows,
            "filtered_out_rows": total_rows - matched_rows,
            "group_count": len(summary_rows),
            "extract_number_attempts": extract_attempts,
            "extract_number_failures": extract_failures,
        },
        referenced_missing_fields=referenced_missing_fields,
    )


def _build_stats_only_explanations(
    total_rows: int,
    matched_rows: int,
    extract_attempts: int,
    extract_failures: int,
    group_count: int,
) -> list[dict[str, Any]]:
    return [
        {"指标": "总行数", "值": total_rows},
        {"指标": "命中行数", "值": matched_rows},
        {"指标": "过滤行数", "值": total_rows - matched_rows},
        {"指标": "分组数量", "值": group_count},
        {"指标": "提取尝试次数", "值": extract_attempts},
        {"指标": "提取失败次数", "值": extract_failures},
    ]


def _find_missing_source_columns(rows: list[dict[str, Any]], field_mappings: list[FieldMapping]) -> list[str]:
    available_columns = set(rows[0].keys()) if rows else set()
    missing: list[str] = []
    for mapping in field_mappings:
        if mapping.source_column and mapping.source_column not in available_columns:
            missing.append(mapping.source_column)
    return missing


def _find_missing_referenced_fields(rule: ConfirmedRule, known_fields: set[str]) -> set[str]:
    missing: set[str] = set()
    for condition in rule.filters:
        if condition.field and condition.field not in known_fields:
            missing.add(condition.field)
    for group_name in rule.group_by:
        if group_name and group_name not in known_fields:
            missing.add(group_name)
    for derived_field in rule.derived_fields:
        for operand in derived_field.operands:
            if operand.type in {"field", "extract_number"} and operand.field and operand.field not in known_fields:
                missing.add(operand.field)
        known_fields.add(derived_field.name)
    for metric in rule.aggregations:
        if metric.field and metric.field not in known_fields:
            missing.add(metric.field)
    return missing


def _build_logical_row(row: dict[str, Any], mapping_by_logical: dict[str, str]) -> dict[str, Any]:
    logical_row = dict(row)
    for logical_name, source_column in mapping_by_logical.items():
        logical_row[logical_name] = row.get(source_column)
    return logical_row


def _build_validation_row(raw_row: dict[str, Any], logical_row: dict[str, Any], matched: bool) -> dict[str, Any]:
    validation_row = dict(raw_row)
    for key, value in logical_row.items():
        if key not in validation_row:
            validation_row[key] = value
    validation_row["__matched__"] = matched
    return validation_row


def _matches_filter(logical_row: dict[str, Any], condition: FilterCondition) -> bool:
    value = logical_row.get(condition.field)
    if condition.operator == "equals":
        return str(value) == str(condition.value)
    if condition.operator == "contains":
        return str(condition.value) in str(value)
    if condition.operator == "not_empty":
        return value not in (None, "")
    raise ValueError(f"Unsupported filter operator: {condition.operator}")


def _apply_aggregation_metric(
    group_record: dict[str, Any],
    distinct_trackers: dict[tuple[tuple[Any, ...], str], set[Any]],
    group_key: tuple[Any, ...],
    logical_row: dict[str, Any],
    metric: AggregationMetric,
) -> None:
    operation = _normalize_operation(metric.operation)
    current_value = _to_decimal(group_record.get(metric.name))

    if operation == "sum":
        group_record[metric.name] = current_value + _to_decimal(logical_row.get(metric.field))
        return

    if operation == "count":
        group_record[metric.name] = int(current_value) + 1
        return

    if operation == "count_distinct":
        tracker_key = (group_key, metric.name)
        tracker = distinct_trackers.setdefault(tracker_key, set())
        tracker.add(logical_row.get(metric.field))
        group_record[metric.name] = len(tracker)
        return

    raise ValueError(f"Unsupported aggregation operation: {metric.operation}")


def _normalize_operation(operation: str) -> str:
    normalized = operation.strip().lower().replace("-", "_")
    aliases = {
        "countdistinct": "count_distinct",
        "distinct_count": "count_distinct",
        "count_distinct": "count_distinct",
        "count": "count",
        "sum": "sum",
    }
    return aliases.get(normalized, normalized)


def _evaluate_derived_field(
    logical_row: dict[str, Any], derived_field: DerivedField
) -> tuple[Decimal, list[dict[str, Any]], list[_ResolvedOperand]]:
    resolved_operands = [_resolve_operand(logical_row, operand) for operand in derived_field.operands]
    values = [operand.value for operand in resolved_operands]
    if derived_field.operation == "multiply":
        result = Decimal("1")
        for value in values:
            result *= value
    elif derived_field.operation == "add":
        result = sum(values, Decimal("0"))
    elif derived_field.operation == "subtract":
        if not values:
            result = Decimal("0")
        else:
            result = values[0]
            for value in values[1:]:
                result -= value
    elif derived_field.operation == "divide":
        if len(values) != 2:
            raise ValueError("Divide operation requires exactly two operands")
        numerator, denominator = values
        result = Decimal("0") if denominator == 0 else numerator / denominator
    else:
        raise ValueError(f"Unsupported derived field operation: {derived_field.operation}")

    symbol = _operation_symbol(derived_field.operation)
    labels = [operand.label for operand in resolved_operands]
    source_fields = f" {symbol} ".join(labels) if labels else ""
    raw_values = "；".join(f"{operand.label}={_format_display_value(operand.raw_value)}" for operand in resolved_operands)
    extracted_values = "；".join(f"{operand.label}={_format_decimal_text(operand.value)}" for operand in resolved_operands)
    methods = "；".join(f"{operand.label}: {operand.method or '未知'}" for operand in resolved_operands)
    expression = f" {symbol} ".join(_format_decimal_text(operand.value) for operand in resolved_operands)

    explanation_rows = [{
        "派生字段": derived_field.name,
        "运算类型": derived_field.operation,
        "来源字段": source_fields,
        "原始值": raw_values,
        "提取结果": extracted_values,
        "提取方式": methods or "非提取字段",
        "计算表达式": expression,
        "计算结果": result,
    }]

    return result, explanation_rows, resolved_operands


def _resolve_operand(logical_row: dict[str, Any], operand: OperandSpec) -> _ResolvedOperand:
    if operand.type == "field":
        return _ResolvedOperand(
            value=_to_decimal(logical_row.get(operand.field)),
            kind="field",
            label=operand.field or "字段",
            method="原始字段",
            raw_value=logical_row.get(operand.field),
            success=True,
        )
    if operand.type == "extract_number":
        raw_value = logical_row.get(operand.field)
        value, method, success = _extract_first_number(raw_value)
        return _ResolvedOperand(
            value=value,
            kind="extract_number",
            label=operand.field or "字段",
            method=method,
            raw_value=raw_value,
            success=success,
        )
    if operand.type == "literal":
        return _ResolvedOperand(
            value=_to_decimal(operand.value),
            kind="literal",
            label="常量",
            method="固定值",
            raw_value=operand.value,
            success=True,
        )
    raise ValueError(f"Unsupported operand type: {operand.type}")


def _extract_first_number(value: Any) -> tuple[Decimal, str, bool]:
    if value is None:
        return Decimal("0"), "未识别", False
    if isinstance(value, (int, float)):
        return _to_decimal(value), "原始数值", True
    text = str(value)
    quantity_match = _extract_quantity_number(text)
    if quantity_match is not None:
        return quantity_match, "数量单位", True

    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if match:
        return Decimal(match.group()), "阿拉伯数字", True

    chinese_match = re.search(r"[负零〇一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟]+", text)
    if not chinese_match:
        return Decimal("0"), "未识别", False

    parsed = _parse_chinese_number(chinese_match.group())
    if parsed is None:
        return Decimal("0"), "未识别", False
    return parsed, "中文数字", True


def _extract_quantity_number(text: str) -> Decimal | None:
    quantity_pattern = re.compile(
        r"([零〇一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟\d]+(?:\.\d+)?)\s*"
        r"(双装|双|件装|件|包装|包|盒装|盒|条装|条|套装|套|个装|个|只装|只)"
    )
    match = quantity_pattern.search(text)
    if not match:
        return None

    token = match.group(1)
    arabic_match = re.fullmatch(r"-?\d+(?:\.\d+)?", token)
    if arabic_match:
        return Decimal(token)

    return _parse_chinese_number(token)


def _parse_chinese_number(token: str) -> Decimal | None:
    normalized = "".join(_normalize_chinese_number_char(char) for char in token if char.strip())
    if not normalized:
        return None

    sign = -1 if normalized.startswith("负") else 1
    if normalized.startswith("负"):
        normalized = normalized[1:]
    if not normalized:
        return None

    digit_map = {
        "零": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    unit_map = {"十": 10, "百": 100, "千": 1000, "万": 10000}

    total = 0
    section = 0
    number = 0
    has_content = False

    for char in normalized:
        if char in digit_map:
            number = digit_map[char]
            has_content = True
            continue
        if char not in unit_map:
            return None

        has_content = True
        unit = unit_map[char]
        if unit == 10000:
            section = (section + number) or 1
            total += section * unit
            section = 0
            number = 0
            continue

        if number == 0:
            number = 1
        section += number * unit
        number = 0

    if not has_content:
        return None

    return Decimal(sign * (total + section + number))


def _normalize_chinese_number_char(char: str) -> str:
    alias_map = {
        "〇": "零",
        "壹": "一",
        "贰": "二",
        "叁": "三",
        "肆": "四",
        "伍": "五",
        "陆": "六",
        "柒": "七",
        "捌": "八",
        "玖": "九",
        "拾": "十",
        "佰": "百",
        "仟": "千",
    }
    return alias_map.get(char, char)


def _to_decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    try:
        return Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _serialize_rows_for_output(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{key: _serialize_output_value(value) for key, value in row.items()} for row in rows]


def _serialize_output_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, float):
        return float(Decimal(str(value)))
    if isinstance(value, tuple):
        return [_serialize_output_value(item) for item in value]
    if isinstance(value, list):
        return [_serialize_output_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize_output_value(item) for key, item in value.items()}
    return value


def _operation_symbol(operation: str) -> str:
    return {
        "multiply": "×",
        "add": "+",
        "subtract": "-",
        "divide": "÷",
    }.get(operation, "→")


def _format_decimal_text(value: Decimal) -> str:
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _format_display_value(value: Any) -> str:
    if isinstance(value, Decimal):
        return _format_decimal_text(value)
    if isinstance(value, float):
        return _format_decimal_text(Decimal(str(value)))
    return str(value)
