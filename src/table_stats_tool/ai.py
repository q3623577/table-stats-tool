from __future__ import annotations

import json
from json import JSONDecodeError
from typing import Any

import httpx
from pydantic import ValidationError

from table_stats_tool.models import (
    AggregationMetric,
    DerivedField,
    FieldMapping,
    RuleDraftResponse,
    SpecParseSuggestion,
)
from table_stats_tool.storage import LocalStorage

AI_REQUEST_TIMEOUT_SECONDS = 120.0

ENGLISH_NAME_ALIASES = {
    "order_status": "订单状态",
    "status": "订单状态",
    "order_number": "订单号",
    "order_no": "订单号",
    "merchant_sku": "商家编码-商品维度",
    "merchant_product_code": "商家编码-商品维度",
    "merchant_code_product_dimension": "商家编码-商品维度",
    "group_name": "分组",
    "product_name": "商品",
    "product": "商品",
    "product_spec": "商品规格",
    "spec": "商品规格",
    "product_quantity": "商品数量",
    "quantity": "商品数量",
    "merchant_received_amount": "商家实收",
    "merchant_receipt_amount": "商家实收",
    "merchant_received": "商家实收",
    "received_amount": "商家实收",
    "user_paid_amount": "用户实付",
    "sales_pairs": "销售双数",
    "pair_count": "销售双数",
    "sales_amount": "销售额",
    "order_count": "单量",
    "count_orders": "单量",
    "gmv": "销售额",
}


class AIGenerationError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class OpenAICompatibleAiService:
    def __init__(self, storage: LocalStorage):
        self.storage = storage

    def generate_rule(
        self,
        natural_language_request: str,
        columns: list[str],
        sample_rows: list[dict[str, Any]],
    ) -> RuleDraftResponse:
        payload = self._request_json_object(
            _build_rule_prompt(natural_language_request, columns, sample_rows),
            system_prompt=(
                "你是一个表格统计规则生成器。"
                "只输出一个 JSON 对象，不要输出 Markdown 或额外解释。"
                "逻辑字段名、分组维度、筛选字段、派生字段名、聚合字段引用优先使用中文业务名。"
            ),
        )

        try:
            rule = RuleDraftResponse.model_validate(payload)
        except ValidationError as exc:
            raise AIGenerationError("AI 返回的规则格式无法解析，请重试或更换模型。", status_code=502) from exc

        normalized_rule = _normalize_rule_names(rule)
        normalized_rule = _apply_pair_parser_defaults(normalized_rule)
        normalized_rule.requires_confirmation = _requires_confirmation(normalized_rule)
        return normalized_rule

    def suggest_spec_quantity(self, raw_text: str, normalized_text: str, target_unit: str) -> SpecParseSuggestion:
        payload = self._request_json_object(
            _build_spec_quantity_prompt(raw_text, normalized_text, target_unit),
            system_prompt=(
                "你是一个商品规格数量解析助手。"
                "只输出一个 JSON 对象。"
                "如果无法稳定判断，resolved_value 设为 null，confidence 设为 none。"
            ),
        )

        try:
            return SpecParseSuggestion.model_validate(payload)
        except ValidationError as exc:
            raise AIGenerationError("AI 返回的规格解析建议格式无效。", status_code=502) from exc

    def _request_json_object(self, prompt: str, system_prompt: str) -> dict[str, Any]:
        settings = self.storage.get_ai_settings()
        if not settings.base_url or not settings.api_key or not settings.model:
            raise ValueError("请先配置 AI 的 Base URL、API Key 和 Model")

        url = settings.base_url.rstrip("/") + "/chat/completions"
        try:
            response = httpx.post(
                url,
                headers={
                    "Authorization": f"Bearer {settings.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": settings.model,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=AI_REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            response_payload = response.json()
            content = response_payload["choices"][0]["message"]["content"]
            return json.loads(_strip_code_fence(content))
        except httpx.TimeoutException as exc:
            raise AIGenerationError(
                "AI 生成结果超时了。当前模型响应较慢，请稍后重试，或换用更快的模型。",
                status_code=504,
            ) from exc
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text.strip()[:500] if exc.response is not None else "unknown error"
            raise AIGenerationError(f"AI 接口调用失败：{detail}", status_code=502) from exc
        except (KeyError, JSONDecodeError) as exc:
            raise AIGenerationError("AI 返回的 JSON 内容无法解析，请重试或更换模型。", status_code=502) from exc


def _build_rule_prompt(
    natural_language_request: str,
    columns: list[str],
    sample_rows: list[dict[str, Any]],
) -> str:
    schema = {
        "natural_language_request": natural_language_request,
        "field_mappings": [
            {
                "logical_name": "中文或用户可读字段名",
                "source_column": "原始列名或null",
                "confidence": 0.0,
                "confirmed": False,
                "reasoning": "识别理由",
            }
        ],
        "filters": [{"field": "字段名", "operator": "equals|contains|not_empty", "value": "值"}],
        "group_by": ["字段名"],
        "derived_fields": [
            {
                "name": "输出字段名",
                "operation": "multiply|add|subtract|divide",
                "operands": [{"type": "field|extract_number|literal", "field": "字段名", "value": 1}],
            }
        ],
        "aggregations": [{"name": "输出列名", "field": "字段名", "operation": "sum|count|count_distinct"}],
    }
    return (
        "根据下面的用户需求、列名和样例值，生成结构化统计规则。\n"
        "如果字段无法 100% 确认，请把 confirmed 设为 false，并降低 confidence。\n"
        "规则要支持任意字段统计，不要假设系统只认识固定业务字段。\n"
        "field_mappings 可以给出你推荐的显示字段名，但 source_column 必须准确对应原始列。\n"
        "group_by、filters.field、derived_fields.operands.field、aggregations.field 必须引用 field_mappings 或 derived_fields 中存在的字段名。\n"
        "aggregations.operation 只使用 sum、count、count_distinct。\n"
        "derived_fields.operation 只使用 multiply、add、subtract、divide。\n"
        f"用户需求: {natural_language_request}\n"
        f"列名: {json.dumps(columns, ensure_ascii=False)}\n"
        f"样例值: {json.dumps(sample_rows, ensure_ascii=False)}\n"
        f"输出 JSON schema 示例: {json.dumps(schema, ensure_ascii=False)}"
    )


def _build_spec_quantity_prompt(raw_text: str, normalized_text: str, target_unit: str) -> str:
    schema = {
        "resolved_value": 2,
        "confidence": "high|medium|low|none",
        "reasoning": "简短说明",
    }
    return (
        "请解析下面这个商品规格文本中的目标单位数量。\n"
        "如果无法稳定判断，请把 resolved_value 设为 null，confidence 设为 none。\n"
        "不要输出额外解释，只输出 JSON。\n"
        f"原始文本: {raw_text}\n"
        f"标准化文本: {normalized_text}\n"
        f"目标单位: {target_unit}\n"
        f"输出 JSON schema 示例: {json.dumps(schema, ensure_ascii=False)}"
    )


def _normalize_rule_names(rule: RuleDraftResponse) -> RuleDraftResponse:
    alias_map: dict[str, str] = {}

    normalized_mappings: list[FieldMapping] = []
    for mapping in rule.field_mappings:
        normalized_name = _normalize_business_name(mapping.logical_name, mapping.source_column)
        alias_map[mapping.logical_name] = normalized_name
        normalized_mappings.append(mapping.model_copy(update={"logical_name": normalized_name}))

    normalized_derived_fields: list[DerivedField] = []
    for derived_field in rule.derived_fields:
        normalized_name = _normalize_business_name(derived_field.name)
        alias_map[derived_field.name] = normalized_name
        normalized_operands = []
        for operand in derived_field.operands:
            normalized_field = _remap_name(operand.field, alias_map)
            normalized_operands.append(operand.model_copy(update={"field": normalized_field}))
        normalized_derived_fields.append(
            derived_field.model_copy(update={"name": normalized_name, "operands": normalized_operands})
        )

    normalized_filters = [
        filter_condition.model_copy(update={"field": _remap_name(filter_condition.field, alias_map)})
        for filter_condition in rule.filters
    ]
    normalized_group_by = [_remap_name(group_name, alias_map) for group_name in rule.group_by]

    normalized_aggregations: list[AggregationMetric] = []
    for metric in rule.aggregations:
        normalized_aggregations.append(
            metric.model_copy(
                update={
                    "name": _normalize_business_name(metric.name),
                    "field": _remap_name(metric.field, alias_map),
                }
            )
        )

    return rule.model_copy(
        update={
            "field_mappings": normalized_mappings,
            "filters": normalized_filters,
            "group_by": normalized_group_by,
            "derived_fields": normalized_derived_fields,
            "aggregations": normalized_aggregations,
        }
    )


def _apply_pair_parser_defaults(rule: RuleDraftResponse) -> RuleDraftResponse:
    normalized_derived_fields: list[DerivedField] = []
    for derived_field in rule.derived_fields:
        operands = []
        for operand in derived_field.operands:
            should_use_pair_parser = (
                operand.type == "extract_number"
                and operand.field == "商品规格"
                and derived_field.name in {"销售双数", "双数"}
            )
            if should_use_pair_parser:
                operands.append(
                    operand.model_copy(update={"parser_profile": "spec_quantity", "target_unit": "双"})
                )
            else:
                operands.append(operand)
        normalized_derived_fields.append(derived_field.model_copy(update={"operands": operands}))
    return rule.model_copy(update={"derived_fields": normalized_derived_fields})


def _remap_name(name: str | None, alias_map: dict[str, str]) -> str | None:
    if name is None:
        return None
    if name in alias_map:
        return alias_map[name]
    return _normalize_business_name(name)


def _normalize_business_name(name: str | None, source_column: str | None = None) -> str | None:
    if name is None:
        return None

    source_based_name = _friendly_name_from_source_column(source_column)
    if source_based_name:
        return source_based_name

    normalized_key = _to_alias_key(name)
    if normalized_key in ENGLISH_NAME_ALIASES:
        return ENGLISH_NAME_ALIASES[normalized_key]
    return name


def _friendly_name_from_source_column(source_column: str | None) -> str | None:
    if not source_column:
        return None
    if "订单状态" in source_column:
        return "订单状态"
    if "订单号" in source_column:
        return "订单号"
    if "商家编码-商品维度" in source_column:
        return "商家编码-商品维度"
    if source_column == "商品" or "商品名称" in source_column:
        return "商品"
    if "商品规格" in source_column:
        return "商品规格"
    if "商品数量" in source_column:
        return "商品数量"
    if "商家实收" in source_column:
        return "商家实收"
    if "用户实付" in source_column:
        return "用户实付"
    return None


def _to_alias_key(name: str) -> str:
    return name.strip().lower().replace("-", "_").replace(" ", "_").replace("/", "_")


def _strip_code_fence(content: str) -> str:
    stripped = content.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        return "\n".join(lines[1:-1])
    return stripped


def _requires_confirmation(rule: RuleDraftResponse) -> bool:
    return any(
        (not mapping.confirmed) or mapping.confidence < 0.85 or not mapping.source_column
        for mapping in rule.field_mappings
    )
