from pathlib import Path

from fastapi.testclient import TestClient

from table_stats_tool.main import create_app
from table_stats_tool.models import (
    AggregationMetric,
    ConfirmedRule,
    DerivedField,
    FieldMapping,
    SpecRuleEvaluationSample,
    SpecRulePack,
    SpecRulePackRule,
)
from table_stats_tool.spec_parsing import parse_spec_quantity
from table_stats_tool.spec_rule_pack import evaluate_spec_rule_pack_samples
from table_stats_tool.storage import LocalStorage


class FakeAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):  # pragma: no cover - not used here
        raise AssertionError("unexpected generate_rule call")

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):  # pragma: no cover - not used here
        return None


def _build_rule_pack() -> SpecRulePack:
    return SpecRulePack(
        rules=[
            SpecRulePackRule(
                id="color-sum",
                name="颜色数量累加",
                target_unit="双",
                match_type="keyword_strategy",
                pattern="(?:白色|黑色|奶白)",
                extract_strategy="sum_color_prefixed_numbers",
                confidence="high",
                priority=10,
                enabled=True,
                examples=["2白色+3黑色", "1黑色2浅灰"],
            ),
            SpecRulePackRule(
                id="boxed-pairs",
                name="匹配 X双",
                target_unit="双",
                match_type="regex_extract",
                pattern=r"(?P<value>\d+)双(?:装)?",
                extract_strategy="take_first_unit_number",
                confidence="high",
                priority=20,
                enabled=True,
                examples=["7双装"],
            ),
        ]
    )


def _build_spec_quantity_rule() -> ConfirmedRule:
    return ConfirmedRule(
        natural_language_request="test",
        dataset_id=None,
        field_mappings=[
            FieldMapping(logical_name="规格文本", source_column="规格文本", confidence=1.0, confirmed=True),
            FieldMapping(logical_name="商品数量(件)", source_column="商品数量(件)", confidence=1.0, confirmed=True),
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
                    {"type": "field", "field": "商品数量(件)"},
                ],
            )
        ],
        aggregations=[AggregationMetric(name="双数", field="双数", operation="sum")],
        requires_confirmation=False,
    )


def test_parse_spec_quantity_applies_rule_pack_before_deterministic_fallback():
    result = parse_spec_quantity("2白色+3黑色,【特价精选】7.11折1031件+", "双", rule_pack=_build_rule_pack())

    assert result.value == 5
    assert result.method == "rule_pack_sum"
    assert result.rule_name == "颜色数量累加"


def test_validate_uses_saved_rule_pack_before_reporting_spec_issue(tmp_path):
    storage = LocalStorage(tmp_path)
    storage.save_spec_rule_pack(_build_rule_pack())
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    csv_text = '分组,规格文本,商品数量(件)\nA,"2白色+3黑色,【特价精选】7.11折1031件+",1\n'
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", csv_text.encode("utf-8"), "text/csv")})
    dataset_id = upload.json()["dataset_id"]

    response = client.post(
        "/api/rules/validate",
        json={
            "dataset_id": dataset_id,
            "natural_language_request": "",
            "field_mappings": [
                {"logical_name": "分组", "source_column": "分组", "confidence": 1.0, "confirmed": True},
                {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
                {"logical_name": "商品数量(件)", "source_column": "商品数量(件)", "confidence": 1.0, "confirmed": True},
            ],
            "filters": [],
            "group_by": ["分组"],
            "derived_fields": [
                {
                    "name": "双数",
                    "operation": "multiply",
                    "operands": [
                        {"type": "extract_number", "field": "规格文本", "parser_profile": "spec_quantity", "target_unit": "双"},
                        {"type": "field", "field": "商品数量(件)"},
                    ],
                }
            ],
            "aggregations": [{"name": "双数", "field": "双数", "operation": "sum"}],
            "requires_confirmation": False,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["spec_parse_issues"] == []
    assert payload["summary_preview"] == [{"分组": "A", "双数": 5}]
    assert payload["derived_field_samples"][0]["提取方式"].startswith("规格文本: 规则包")


def test_confirm_spec_memory_also_appends_training_samples(tmp_path):
    storage = LocalStorage(tmp_path)
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload = client.post(
        "/api/files/upload",
        files={"file": ("specs.csv", "分组,规格文本,商品数量(件)\nA,2*双,3\n".encode("utf-8"), "text/csv")},
    )
    dataset_id = upload.json()["dataset_id"]

    response = client.post(
        "/api/spec-memory/confirm",
        json={
            "dataset_id": dataset_id,
            "entries": [
                {
                    "raw_text": "2*双",
                    "normalized_text": "2*双",
                    "target_unit": "双",
                    "resolved_value": 2,
                    "source": "manual",
                }
            ],
        },
    )

    assert response.status_code == 200
    training_samples = storage.list_spec_training_samples()
    assert len(training_samples) == 1
    assert training_samples[0].raw_text == "2*双"
    assert training_samples[0].resolved_value == 2
    assert training_samples[0].dataset_context["dataset_id"] == dataset_id


def test_evaluate_spec_rule_pack_reports_conflicts_and_uncovered_samples():
    report = evaluate_spec_rule_pack_samples(
        _build_rule_pack(),
        [
            SpecRuleEvaluationSample(raw_text="2白色+3黑色", target_unit="双", expected_value=5),
            SpecRuleEvaluationSample(raw_text="7双装", target_unit="双", expected_value=7),
            SpecRuleEvaluationSample(raw_text="2白色+3黑色7双装", target_unit="双", expected_value=5),
            SpecRuleEvaluationSample(raw_text="无法识别", target_unit="双", expected_value=0),
        ],
    )

    assert report.total_samples == 4
    assert report.matched_samples == 3
    assert report.correct_samples == 3
    assert report.match_rate == 0.75
    assert report.accuracy_rate == 0.75
    assert report.conflict_samples[0].raw_text == "2白色+3黑色7双装"
    assert report.uncovered_samples[0].raw_text == "无法识别"
    assert any(rule.rule_id == "color-sum" for rule in report.rule_stats)
