from pathlib import Path

from fastapi.testclient import TestClient

from table_stats_tool.aggregation import execute_rule, validate_rule
from table_stats_tool.ai import AIGenerationError
from table_stats_tool.main import create_app
from table_stats_tool.models import AggregationMetric, ConfirmedRule, DerivedField, FieldMapping, RuleDraftResponse, TemplateCreate
from table_stats_tool.storage import LocalStorage


class FakeAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):
        return RuleDraftResponse(natural_language_request=natural_language_request)

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        return None


class CountingSpecAiService(FakeAiService):
    def __init__(self):
        self.spec_calls = []

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        self.spec_calls.append((raw_text, normalized_text, target_unit))
        return {
            "resolved_value": 10,
            "confidence": "medium",
            "reasoning": f"AI 建议将 {raw_text} 解析为 10 {target_unit}",
        }


class TimeoutSpecAiService(FakeAiService):
    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        raise AIGenerationError("AI 解析超时", status_code=504)


class EmptySuggestionSpecAiService(FakeAiService):
    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        return {
            "resolved_value": None,
            "confidence": "none",
            "reasoning": "AI 无法稳定判断",
        }


def _build_spec_quantity_rule(spec_text: str, quantity: int = 1) -> ConfirmedRule:
    return ConfirmedRule(
        natural_language_request="test",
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
        dataset_id=None,
    )


def _build_upload_csv(spec_text: str, quantity: int = 1) -> bytes:
    return f"分组,规格文本,商品数量(件)\nA,{spec_text},{quantity}\n".encode("utf-8")


def _build_api_rule_payload(dataset_id: str) -> dict:
    return {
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
                    {"type": "extract_number", "field": "规格文本", "value": None, "parser_profile": "spec_quantity", "target_unit": "双"},
                    {"type": "field", "field": "商品数量(件)", "value": None},
                ],
            }
        ],
        "aggregations": [{"name": "双数", "field": "双数", "operation": "sum"}],
        "requires_confirmation": False,
    }


def test_spec_quantity_sums_explicit_pair_units_with_color_segments():
    data = [{"分组": "A", "规格文本": "3双黑色+3双奶白", "商品数量(件)": 2}]

    result = execute_rule(data, _build_spec_quantity_rule("3双黑色+3双奶白", 2))

    assert result.summary_rows == [{"分组": "A", "双数": 12}]


def test_spec_quantity_does_not_misread_trailing_item_counts_without_unit():
    data = [
        {
            "分组": "A",
            "规格文本": "4白色+3奶白+3黑色,【特价精选】7.11折 1031件+",
            "商品数量(件)": 2,
        }
    ]

    report = validate_rule(data, _build_spec_quantity_rule("4白色+3奶白+3黑色,【特价精选】7.11折 1031件+", 2))

    assert report.summary_preview == [{"分组": "A", "双数": 0}]
    assert report.spec_parse_issues[0].confidence == "none"
    assert report.spec_parse_issues[0].resolved_value == 0


def test_validate_exposes_ai_status_when_suggestion_is_returned(tmp_path):
    ai_service = CountingSpecAiService()
    client = TestClient(create_app(tmp_path, ai_service=ai_service))
    client.put("/api/settings/ai", json={"base_url": "https://example.test/v1", "api_key": "demo", "model": "demo-model"})
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", _build_upload_csv("4白色+3奶白+3黑色,【特价精选】7.11折 1031件+", 2), "text/csv")})

    response = client.post("/api/rules/validate", json=_build_api_rule_payload(upload.json()["dataset_id"]))

    assert response.status_code == 200
    issue = response.json()["spec_parse_issues"][0]
    assert issue["ai_status"] == "suggested"
    assert issue["ai_message"] is None
    assert issue["ai_suggestion"]["resolved_value"] == 10
    assert len(ai_service.spec_calls) == 1


def test_validate_exposes_skipped_unconfigured_ai_status(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", _build_upload_csv("4白色+3奶白+3黑色,【特价精选】7.11折 1031件+", 2), "text/csv")})

    response = client.post("/api/rules/validate", json=_build_api_rule_payload(upload.json()["dataset_id"]))

    assert response.status_code == 200
    issue = response.json()["spec_parse_issues"][0]
    assert issue["ai_status"] == "skipped_unconfigured"
    assert issue["ai_message"]
    assert issue["ai_suggestion"] is None


def test_validate_exposes_timed_out_ai_status_message(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=TimeoutSpecAiService()))
    client.put("/api/settings/ai", json={"base_url": "https://example.test/v1", "api_key": "demo", "model": "demo-model"})
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", _build_upload_csv("4白色+3奶白+3黑色,【特价精选】7.11折 1031件+", 2), "text/csv")})

    response = client.post("/api/rules/validate", json=_build_api_rule_payload(upload.json()["dataset_id"]))

    assert response.status_code == 200
    issue = response.json()["spec_parse_issues"][0]
    assert issue["ai_status"] == "timed_out"
    assert "超时" in issue["ai_message"]


def test_validate_exposes_no_suggestion_when_ai_returns_no_usable_value(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=EmptySuggestionSpecAiService()))
    client.put("/api/settings/ai", json={"base_url": "https://example.test/v1", "api_key": "demo", "model": "demo-model"})
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", _build_upload_csv("4白色+3奶白+3黑色,【特价精选】7.11折 1031件+", 2), "text/csv")})

    response = client.post("/api/rules/validate", json=_build_api_rule_payload(upload.json()["dataset_id"]))

    assert response.status_code == 200
    issue = response.json()["spec_parse_issues"][0]
    assert issue["ai_status"] == "no_suggestion"
    assert issue["ai_suggestion"] is None
    assert issue["ai_message"]


def test_confirmed_spec_memory_is_reused_on_same_dataset_after_revalidate(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload = client.post("/api/files/upload", files={"file": ("specs.csv", _build_upload_csv("2*双", 3), "text/csv")})
    payload = _build_api_rule_payload(upload.json()["dataset_id"])

    first_validate = client.post("/api/rules/validate", json=payload)

    assert first_validate.status_code == 200
    assert first_validate.json()["spec_parse_issues"][0]["confidence"] == "low"

    confirm_response = client.post(
        "/api/spec-memory/confirm",
        json={
            "entries": [
                {
                    "raw_text": "2*双",
                    "normalized_text": "2*双",
                    "target_unit": "双",
                    "resolved_value": 2,
                    "source": "ai",
                }
            ]
        },
    )

    assert confirm_response.status_code == 200

    second_validate = client.post("/api/rules/validate", json=payload)

    assert second_validate.status_code == 200
    second_payload = second_validate.json()
    assert second_payload["spec_parse_issues"] == []
    assert second_payload["summary_preview"] == [{"分组": "A", "双数": 6}]


def test_home_page_restores_ai_settings_and_scrollable_export_choices(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    response = client.get("/")
    styles_css = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "styles.css").read_text(encoding="utf-8")

    assert response.status_code == 200
    assert "AI 设置" in response.text
    assert "保存 AI 设置" in response.text
    assert 'id="baseUrlInput"' in response.text
    assert 'id="apiKeyInput"' in response.text
    assert 'id="modelInput"' in response.text
    assert 'id="saveSettingsButton"' in response.text
    assert 'class="extract-field-pool scroll-panel"' in response.text
    assert 'id="selectedExtractFields"' in response.text
    assert "提取设置概览" in response.text
    assert "可用字段" in response.text
    assert "已选字段" in response.text
    assert 'id="specIssueToolbar"' in response.text
    assert 'id="specIssueBulkApplyAiButton"' in response.text
    assert 'id="specIssueBulkConfirmCurrentButton"' in response.text
    assert 'id="validationSummarySection"' in response.text
    assert 'id="validationPreviewSection"' in response.text
    assert ".scroll-panel" in styles_css
    assert ".collapsible-section" in styles_css
    assert ".spec-issue-toolbar" in styles_css
    assert ".extract-column-editor" in styles_css
    assert ".extract-editor-grid" in styles_css
    assert ".selected-extract-fields" in styles_css
    assert ".extract-column-chip" in styles_css
    assert "max-height:" in styles_css
    assert "overflow-y: auto;" in styles_css


def test_home_and_static_assets_disable_cache(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    home = client.get("/")
    app_js = client.get("/static/app.js")

    assert home.status_code == 200
    assert app_js.status_code == 200
    assert home.headers["cache-control"] == "no-store"
    assert app_js.headers["cache-control"] == "no-store"


def test_legacy_pair_template_is_upgraded_with_spec_quantity_defaults(tmp_path):
    storage = LocalStorage(tmp_path)
    template = storage.save_template(
        TemplateCreate(
            name="旧模板",
            dataset_id=None,
            natural_language_request="",
            field_mappings=[
                {"logical_name": "商品规格", "source_column": "商品规格", "confidence": 1.0, "confirmed": True},
                {"logical_name": "商品数量(件)", "source_column": "商品数量(件)", "confidence": 1.0, "confirmed": True},
            ],
            filters=[],
            group_by=[],
            derived_fields=[
                {
                    "name": "双数",
                    "operation": "multiply",
                    "operands": [
                        {"type": "extract_number", "field": "商品规格", "value": None},
                        {"type": "field", "field": "商品数量(件)", "value": None},
                    ],
                }
            ],
            aggregations=[{"name": "双数", "field": "双数", "operation": "sum"}],
            requires_confirmation=False,
        )
    )

    loaded = storage.get_template(template.id)
    operand = loaded.derived_fields[0].operands[0]

    assert operand.parser_profile == "spec_quantity"
    assert operand.target_unit == "双"
