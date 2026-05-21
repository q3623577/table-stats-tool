from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from table_stats_tool.models import (
    AggregationMetric,
    ConfirmedRule,
    DerivedField,
    ExtractColumnConfig,
    ExtractColumnState,
    FieldMapping,
    FilterCondition,
    OperandSpec,
    RuleExecutionRequest,
    SpecRulePack,
    RuleValidationResponse,
    SpecMemoryEntry,
    SpecParseIssue,
    ValidationStats,
)
from table_stats_tool.spec_parsing import (
    SpecQuantityParseResult,
    build_spec_memory_key,
    parse_spec_quantity,
)


@dataclass
class AggregationResult:
    summary_rows: list[dict[str, Any]]
    validation_rows: list[dict[str, Any]]
    extract_rows: list[dict[str, Any]]
    extract_fields: list[str]
    explanation_rows: list[dict[str, Any]]
    stats: dict[str, Any]


@dataclass
class RuleEvaluation:
    validation_report: RuleValidationResponse
    aggregation_result: AggregationResult


@dataclass
class _ResolvedOperand:
    value: Decimal
    kind: str
    label: str
    method: str | None = None
    raw_value: Any = None
    success: bool | None = None
    spec_parse_result: SpecQuantityParseResult | None = None


@dataclass
class _SpecParseIssueAccumulator:
    raw_text: str
    normalized_text: str
    target_unit: str
    resolved_value: Decimal
    confidence: str
    method: str
    occurrence_count: int
    sample_rows: list[dict[str, Any]]


@dataclass
class _RuleExecutionArtifacts:
    summary_rows: list[dict[str, Any]]
    validation_rows: list[dict[str, Any]]
    all_source_rows: list[dict[str, Any]]
    all_logical_rows: list[dict[str, Any]]
    matched_source_rows: list[dict[str, Any]]
    matched_logical_rows: list[dict[str, Any]]
    derived_samples: list[dict[str, Any]]
    explanation_rows: list[dict[str, Any]]
    stats: dict[str, Any]
    referenced_missing_fields: set[str]
    available_fields: list[str]
    source_columns: list[str]
    spec_parse_issues: list[SpecParseIssue]


def execute_rule(
    rows: list[dict[str, Any]],
    rule: RuleExecutionRequest,
    spec_memory: dict[str, SpecMemoryEntry] | None = None,
    spec_rule_pack: SpecRulePack | None = None,
) -> AggregationResult:
    evaluation = evaluate_rule(rows, rule, spec_memory=spec_memory, spec_rule_pack=spec_rule_pack)
    if evaluation.validation_report.blocking_errors:
        raise ValueError("; ".join(evaluation.validation_report.blocking_errors))
    return evaluation.aggregation_result


def validate_rule(
    rows: list[dict[str, Any]],
    rule: RuleExecutionRequest,
    spec_memory: dict[str, SpecMemoryEntry] | None = None,
    spec_rule_pack: SpecRulePack | None = None,
) -> RuleValidationResponse:
    return evaluate_rule(rows, rule, spec_memory=spec_memory, spec_rule_pack=spec_rule_pack).validation_report


def evaluate_rule(
    rows: list[dict[str, Any]],
    rule: ConfirmedRule | RuleExecutionRequest,
    spec_memory: dict[str, SpecMemoryEntry] | None = None,
    spec_rule_pack: SpecRulePack | None = None,
) -> RuleEvaluation:
    request = _coerce_execution_request(rule)
    blocking_errors: list[str] = []
    warnings: list[str] = []

    unconfirmed = [mapping.logical_name for mapping in request.field_mappings if not mapping.confirmed]
    if unconfirmed:
        blocking_errors.append(f"以下字段映射尚未确认：{', '.join(unconfirmed)}")

    missing_source_columns = _find_missing_source_columns(rows, request.field_mappings)
    for source_column in missing_source_columns:
        blocking_errors.append(f"源字段不存在：{source_column}")

    artifacts = _materialize_rule(rows, request, spec_memory=spec_memory or {}, spec_rule_pack=spec_rule_pack)

    for field_name in sorted(artifacts.referenced_missing_fields):
        blocking_errors.append(f"聚合字段未映射：{field_name}")

    extract_plan = _build_extract_plan(
        request,
        artifacts.available_fields,
        artifacts.source_columns,
        request.extra_extract_fields,
    )
    if extract_plan["unknown_extra_fields"]:
        blocking_errors.append(f"不存在的补充字段：{', '.join(extract_plan['unknown_extra_fields'])}")

    if request.export_mode in {"summary_only", "summary_with_extract"}:
        if not request.group_by:
            blocking_errors.append("统计导出至少需要一个分组字段。")
        if not request.aggregations:
            blocking_errors.append("统计导出至少需要一个聚合指标。")

    if request.export_mode in {"extract_only", "summary_with_extract"} and not extract_plan["extract_field_names"]:
        blocking_errors.append("当前规则没有可导出的提取字段，请先配置涉及字段或补充字段。")

    if request.extract_row_scope == "all_rows" and not request.filters:
        warnings.append("当前提取表将导出全部原始行。")

    if artifacts.stats["matched_rows"] == 0:
        warnings.append("筛选后没有命中任何数据，请检查筛选条件。")

    if request.export_mode in {"summary_only", "summary_with_extract"} and artifacts.stats["group_count"] <= 1 and artifacts.stats["matched_rows"] > 0:
        warnings.append("当前结果只有 1 个分组，请确认分组字段是否合理。")

    attempts = artifacts.stats["extract_number_attempts"]
    failures = artifacts.stats["extract_number_failures"]
    if attempts > 0 and failures / attempts >= 0.4:
        warnings.append(f"提取数字成功率较低：{attempts - failures}/{attempts} 成功。")

    if artifacts.spec_parse_issues:
        warnings.append(f"规格数量解析存在 {len(artifacts.spec_parse_issues)} 条低置信或未识别项，请在执行前检查中确认。")

    for metric in request.aggregations:
        if request.export_mode in {"summary_only", "summary_with_extract"} and metric.operation.strip().lower() == "sum":
            values = [row.get(metric.name, 0) for row in artifacts.summary_rows]
            if artifacts.stats["matched_rows"] > 0 and all(_to_decimal(value) == 0 for value in values):
                warnings.append(f"聚合结果“{metric.name}”全部为 0，请检查字段映射或计算规则。")

    extract_rows = _build_extract_rows(
        artifacts,
        request.extract_row_scope,
        extract_plan["extract_columns"],
    )

    validation_report = RuleValidationResponse(
        blocking_errors=blocking_errors,
        warnings=warnings,
        preview_rows=[row for row in artifacts.validation_rows if row.get("__matched__")][:5] if not blocking_errors else [],
        derived_field_samples=artifacts.derived_samples[:8],
        summary_preview=artifacts.summary_rows[:5] if not blocking_errors and request.export_mode in {"summary_only", "summary_with_extract"} else [],
        extract_preview_rows=extract_rows[:5] if not blocking_errors else [],
        extract_field_names=extract_plan["extract_field_names"],
        extract_columns=extract_plan["extract_columns"],
        extract_total_rows=len(extract_rows),
        extract_template_id=request.extract_template_id,
        extract_template_messages=extract_plan["messages"],
        spec_parse_issues=artifacts.spec_parse_issues,
        stats=ValidationStats.model_validate(artifacts.stats),
        preview_total_count=artifacts.stats["matched_rows"],
        summary_total_count=artifacts.stats["group_count"] if request.export_mode in {"summary_only", "summary_with_extract"} else 0,
        derived_sample_total_count=len(artifacts.derived_samples),
    )
    aggregation_result = AggregationResult(
        summary_rows=artifacts.summary_rows,
        validation_rows=artifacts.validation_rows,
        extract_rows=extract_rows,
        extract_fields=extract_plan["extract_field_names"],
        explanation_rows=artifacts.explanation_rows,
        stats=artifacts.stats,
    )
    return RuleEvaluation(validation_report=validation_report, aggregation_result=aggregation_result)


def _coerce_execution_request(rule: ConfirmedRule | RuleExecutionRequest) -> RuleExecutionRequest:
    if isinstance(rule, RuleExecutionRequest):
        return rule
    return RuleExecutionRequest.model_validate(rule.model_dump())


def _build_extract_plan(
    rule: RuleExecutionRequest,
    available_fields: list[str],
    source_columns: list[str],
    extra_extract_fields: list[str],
) -> dict[str, Any]:
    derived_names = {field.name for field in rule.derived_fields if field.name}
    logical_names = {mapping.logical_name for mapping in rule.field_mappings if mapping.logical_name}
    auto_candidates = _build_auto_extract_candidates(rule, available_fields)
    catalog = _build_extract_column_catalog(logical_names, derived_names, available_fields, source_columns)
    unknown_extra_fields: list[str] = []
    messages: list[str] = []

    if rule.extract_column_configs:
        configured_columns: list[ExtractColumnState] = []
        used_keys: set[tuple[str, str]] = set()

        for index, config in enumerate(sorted(rule.extract_column_configs, key=lambda item: (item.order, item.display_name, item.field_key))):
            key = (config.field_kind, config.field_key)
            catalog_item = catalog.get(key)
            source_status = catalog_item.source_status if catalog_item else "missing"
            display_name = config.display_name or config.field_key
            configured_columns.append(
                ExtractColumnState(
                    field_key=config.field_key,
                    field_kind=config.field_kind,
                    display_name=display_name,
                    enabled=config.enabled,
                    order=index,
                    source_status=source_status,
                )
            )
            used_keys.add(key)

        next_order = len(configured_columns)
        appended_columns = 0
        for candidate in auto_candidates:
            key = (candidate.field_kind, candidate.field_key)
            if key in used_keys:
                continue
            configured_columns.append(
                candidate.model_copy(
                    update={
                        "order": next_order,
                        "source_status": "new_untemplated",
                    }
                )
            )
            next_order += 1
            appended_columns += 1

        missing_columns = sum(1 for column in configured_columns if column.source_status == "missing")
        if missing_columns:
            messages.append(f"模板中有 {missing_columns} 列在当前规则或文件中不存在，已跳过。")
        if appended_columns:
            messages.append(f"当前规则新增 {appended_columns} 列未被模板覆盖，已自动追加到末尾。")

        enabled_columns = [column for column in configured_columns if column.enabled and column.source_status != "missing"]
        return {
            "extract_columns": configured_columns,
            "extract_field_names": [column.display_name for column in enabled_columns],
            "unknown_extra_fields": unknown_extra_fields,
            "messages": messages,
        }

    source_fields: list[str] = []
    derived_fields: list[str] = []

    def append_unique(target: list[str], field_name: str | None) -> None:
        if field_name and field_name not in target:
            target.append(field_name)

    for condition in rule.filters:
        target = derived_fields if condition.field in derived_names else source_fields
        append_unique(target, condition.field)

    for group_name in rule.group_by:
        target = derived_fields if group_name in derived_names else source_fields
        append_unique(target, group_name)

    for metric in rule.aggregations:
        target = derived_fields if metric.field in derived_names else source_fields
        append_unique(target, metric.field)

    for derived_field in rule.derived_fields:
        for operand in derived_field.operands:
            if operand.type in {"field", "extract_number"}:
                target = derived_fields if operand.field in derived_names else source_fields
                append_unique(target, operand.field)
        append_unique(derived_fields, derived_field.name)

    extract_fields: list[str] = []
    available = set(available_fields)
    extract_fields.extend(field_name for field_name in source_fields if field_name in available)
    extract_fields.extend(field_name for field_name in derived_fields if field_name in available and field_name not in extract_fields)

    for field_name in extra_extract_fields:
        config = _infer_extract_column_config(field_name, logical_names, derived_names, source_columns)
        if not _is_extract_column_available(config, available_fields, source_columns):
            append_unique(unknown_extra_fields, field_name)
            continue
        append_unique(extract_fields, field_name)

    extract_columns = [
        ExtractColumnState(
            field_key=field_name,
            field_kind=_infer_field_kind(field_name, logical_names, derived_names, source_columns),
            display_name=field_name,
            enabled=True,
            order=index,
            source_status="available",
        )
        for index, field_name in enumerate(extract_fields)
    ]
    return {
        "extract_columns": extract_columns,
        "extract_field_names": [column.display_name for column in extract_columns],
        "unknown_extra_fields": unknown_extra_fields,
        "messages": messages,
    }


def _build_extract_rows(
    artifacts: _RuleExecutionArtifacts,
    row_scope: str,
    extract_columns: list[ExtractColumnState],
) -> list[dict[str, Any]]:
    enabled_columns = [column for column in extract_columns if column.enabled and column.source_status != "missing"]
    if not enabled_columns:
        return []

    source_rows = artifacts.all_source_rows if row_scope == "all_rows" else artifacts.matched_source_rows
    logical_rows = artifacts.all_logical_rows if row_scope == "all_rows" else artifacts.matched_logical_rows
    rows = []
    for source_row, logical_row in zip(source_rows, logical_rows):
        extract_row = {}
        for column in enabled_columns:
            extract_row[column.display_name] = _resolve_extract_column_value(source_row, logical_row, column)
        rows.append(extract_row)
    return _serialize_rows_for_output(rows)


def _build_auto_extract_candidates(rule: RuleExecutionRequest, available_fields: list[str]) -> list[ExtractColumnState]:
    derived_names = {field.name for field in rule.derived_fields if field.name}
    logical_names = {mapping.logical_name for mapping in rule.field_mappings if mapping.logical_name}
    source_fields: list[str] = []
    derived_fields: list[str] = []

    def append_unique(target: list[str], field_name: str | None) -> None:
        if field_name and field_name not in target:
            target.append(field_name)

    for condition in rule.filters:
        target = derived_fields if condition.field in derived_names else source_fields
        append_unique(target, condition.field)
    for group_name in rule.group_by:
        target = derived_fields if group_name in derived_names else source_fields
        append_unique(target, group_name)
    for metric in rule.aggregations:
        target = derived_fields if metric.field in derived_names else source_fields
        append_unique(target, metric.field)
    for derived_field in rule.derived_fields:
        for operand in derived_field.operands:
            if operand.type in {"field", "extract_number"}:
                target = derived_fields if operand.field in derived_names else source_fields
                append_unique(target, operand.field)
        append_unique(derived_fields, derived_field.name)

    fields = [field_name for field_name in source_fields if field_name in available_fields]
    fields.extend(field_name for field_name in derived_fields if field_name in available_fields and field_name not in fields)
    return [
        ExtractColumnState(
            field_key=field_name,
            field_kind=_infer_field_kind(field_name, logical_names, derived_names, []),
            display_name=field_name,
            enabled=True,
            order=index,
            source_status="available",
        )
        for index, field_name in enumerate(fields)
    ]


def _build_extract_column_catalog(
    logical_names: set[str],
    derived_names: set[str],
    available_fields: list[str],
    source_columns: list[str],
) -> dict[tuple[str, str], ExtractColumnState]:
    available = set(available_fields)
    catalog: dict[tuple[str, str], ExtractColumnState] = {}

    for field_name in sorted(source_columns):
        catalog[("source_column", field_name)] = ExtractColumnState(
            field_key=field_name,
            field_kind="source_column",
            display_name=field_name,
            enabled=True,
            order=0,
            source_status="available",
        )

    for field_name in sorted(logical_names):
        catalog[("logical_field", field_name)] = ExtractColumnState(
            field_key=field_name,
            field_kind="logical_field",
            display_name=field_name,
            enabled=True,
            order=0,
            source_status="available" if field_name in available else "missing",
        )

    for field_name in sorted(derived_names):
        catalog[("derived_field", field_name)] = ExtractColumnState(
            field_key=field_name,
            field_kind="derived_field",
            display_name=field_name,
            enabled=True,
            order=0,
            source_status="available" if field_name in available else "missing",
        )

    return catalog


def _infer_extract_column_config(
    field_name: str,
    logical_names: set[str],
    derived_names: set[str],
    source_columns: list[str],
) -> ExtractColumnConfig:
    return ExtractColumnConfig(
        field_key=field_name,
        field_kind=_infer_field_kind(field_name, logical_names, derived_names, source_columns),
        display_name=field_name,
        enabled=True,
        order=0,
    )


def _infer_field_kind(
    field_name: str,
    logical_names: set[str],
    derived_names: set[str],
    source_columns: list[str],
) -> str:
    if field_name in derived_names:
        return "derived_field"
    if field_name in logical_names:
        return "logical_field"
    if field_name in source_columns:
        return "source_column"
    return "logical_field"


def _is_extract_column_available(
    config: ExtractColumnConfig,
    available_fields: list[str],
    source_columns: list[str],
) -> bool:
    if config.field_kind == "source_column":
        return config.field_key in source_columns
    return config.field_key in set(available_fields)


def _resolve_extract_column_value(
    source_row: dict[str, Any],
    logical_row: dict[str, Any],
    column: ExtractColumnState,
) -> Any:
    if column.field_kind == "source_column":
        return source_row.get(column.field_key)
    return logical_row.get(column.field_key)


def _materialize_rule(
    rows: list[dict[str, Any]],
    rule: ConfirmedRule,
    spec_memory: dict[str, SpecMemoryEntry],
    spec_rule_pack: SpecRulePack | None,
) -> _RuleExecutionArtifacts:
    mapping_by_logical = {mapping.logical_name: mapping.source_column for mapping in rule.field_mappings if mapping.source_column}
    known_fields = set(mapping_by_logical)
    referenced_missing_fields = _find_missing_referenced_fields(rule, known_fields)

    validation_rows: list[dict[str, Any]] = []
    all_source_rows: list[dict[str, Any]] = []
    all_logical_rows: list[dict[str, Any]] = []
    matched_source_rows: list[dict[str, Any]] = []
    matched_logical_rows: list[dict[str, Any]] = []
    derived_samples: list[dict[str, Any]] = []
    explanation_rows: list[dict[str, Any]] = []
    grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
    distinct_trackers: dict[tuple[tuple[Any, ...], str], set[Any]] = {}
    available_fields: set[str] = set()
    spec_issue_accumulators: dict[tuple[str, str], _SpecParseIssueAccumulator] = {}
    extract_attempts = 0
    extract_failures = 0
    matched_rows = 0

    for row in rows:
        logical_row = _build_logical_row(row, mapping_by_logical)
        row_explanations: list[dict[str, Any]] = []

        for derived_field in rule.derived_fields:
            value, explanation, resolved_operands = _evaluate_derived_field(logical_row, derived_field, spec_memory, spec_rule_pack)
            logical_row[derived_field.name] = value
            row_explanations.extend(explanation)
            for operand in resolved_operands:
                if operand.kind == "extract_number":
                    extract_attempts += 1
                    if not operand.success:
                        extract_failures += 1
                    _record_spec_parse_issue(spec_issue_accumulators, operand, row)

        available_fields.update(logical_row.keys())
        all_source_rows.append(dict(row))
        all_logical_rows.append(dict(logical_row))
        matched = all(_matches_filter(logical_row, condition) for condition in rule.filters)
        validation_rows.append(_build_validation_row(row, logical_row, matched))
        explanation_rows.extend(row_explanations)

        if row_explanations and len(derived_samples) < 20:
            derived_samples.extend(row_explanations)

        if not matched:
            continue

        matched_rows += 1
        matched_source_rows.append(dict(row))
        matched_logical_rows.append(dict(logical_row))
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
        all_source_rows=all_source_rows,
        all_logical_rows=all_logical_rows,
        matched_source_rows=matched_source_rows,
        matched_logical_rows=matched_logical_rows,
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
        available_fields=sorted(available_fields),
        source_columns=list(rows[0].keys()) if rows else [],
        spec_parse_issues=_build_spec_parse_issues(spec_issue_accumulators),
    )


def _record_spec_parse_issue(
    accumulators: dict[tuple[str, str], _SpecParseIssueAccumulator],
    operand: _ResolvedOperand,
    row: dict[str, Any],
) -> None:
    result = operand.spec_parse_result
    if result is None or result.confidence not in {"low", "none"}:
        return

    key = (result.normalized_text, result.target_unit)
    if key not in accumulators:
        accumulators[key] = _SpecParseIssueAccumulator(
            raw_text=result.raw_text,
            normalized_text=result.normalized_text,
            target_unit=result.target_unit,
            resolved_value=result.value,
            confidence=result.confidence,
            method=result.method,
            occurrence_count=0,
            sample_rows=[],
        )

    accumulator = accumulators[key]
    accumulator.occurrence_count += 1
    if len(accumulator.sample_rows) < 3:
        accumulator.sample_rows.append(dict(row))


def _build_spec_parse_issues(
    accumulators: dict[tuple[str, str], _SpecParseIssueAccumulator],
) -> list[SpecParseIssue]:
    issues: list[SpecParseIssue] = []
    for accumulator in sorted(accumulators.values(), key=lambda item: (item.target_unit, item.normalized_text)):
        issues.append(
            SpecParseIssue(
                raw_text=accumulator.raw_text,
                normalized_text=accumulator.normalized_text,
                target_unit=accumulator.target_unit,
                resolved_value=_serialize_output_value(accumulator.resolved_value),
                confidence=accumulator.confidence,
                method=accumulator.method,
                occurrence_count=accumulator.occurrence_count,
                sample_rows=_serialize_rows_for_output(accumulator.sample_rows),
                requires_confirmation=True,
            )
        )
    return issues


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
    logical_row: dict[str, Any],
    derived_field: DerivedField,
    spec_memory: dict[str, SpecMemoryEntry],
    spec_rule_pack: SpecRulePack | None,
) -> tuple[Decimal, list[dict[str, Any]], list[_ResolvedOperand]]:
    resolved_operands = [_resolve_operand(logical_row, operand, spec_memory, spec_rule_pack) for operand in derived_field.operands]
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


def _resolve_operand(
    logical_row: dict[str, Any],
    operand: OperandSpec,
    spec_memory: dict[str, SpecMemoryEntry],
    spec_rule_pack: SpecRulePack | None,
) -> _ResolvedOperand:
    if operand.type == "field":
        raw_value = logical_row.get(operand.field)
        return _ResolvedOperand(
            value=_to_decimal(raw_value),
            kind="field",
            label=operand.field or "字段",
            method="原始字段",
            raw_value=raw_value,
            success=True,
        )

    if operand.type == "extract_number":
        raw_value = logical_row.get(operand.field)
        spec_parse_result = None
        if operand.parser_profile == "spec_quantity" and operand.target_unit:
            normalized_text = parse_spec_quantity(raw_value, operand.target_unit, rule_pack=spec_rule_pack).normalized_text
            memory_entry = spec_memory.get(build_spec_memory_key(normalized_text, operand.target_unit))
            spec_parse_result = parse_spec_quantity(
                raw_value,
                operand.target_unit,
                memory_entry=memory_entry,
                rule_pack=spec_rule_pack,
            )
            return _ResolvedOperand(
                value=spec_parse_result.value,
                kind="extract_number",
                label=operand.field or "字段",
                method=_describe_spec_parse_method(spec_parse_result),
                raw_value=raw_value,
                success=spec_parse_result.success,
                spec_parse_result=spec_parse_result,
            )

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


def _describe_spec_parse_method(result: SpecQuantityParseResult) -> str:
    if result.method == "rule_pack_single":
        return f"规则包: {result.rule_name or '单值规则'}"
    if result.method == "rule_pack_sum":
        return f"规则包: {result.rule_name or '求和规则'}"
    return {
        "dictionary": "记忆词典",
        "unit_sum": "数量单位求和",
        "unit_single": "数量单位",
        "weak_unit": "弱匹配",
        "unresolved": "未识别",
    }.get(result.method, result.method)


def _extract_first_number(value: Any) -> tuple[Decimal, str, bool]:
    if value is None:
        return Decimal("0"), "未识别", False
    if isinstance(value, (int, float)):
        return _to_decimal(value), "原始数字", True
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
    return "" if value is None else str(value)
