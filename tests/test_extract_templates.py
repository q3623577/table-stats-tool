from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from table_stats_tool.main import create_app
from table_stats_tool.models import RuleDraftResponse


class _FakeAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):
        return RuleDraftResponse(
            natural_language_request=natural_language_request,
            field_mappings=[],
            filters=[],
            group_by=[],
            derived_fields=[],
            aggregations=[],
            requires_confirmation=False,
        )

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        return None


def _build_generic_csv_bytes():
    csv_text = (
        "阶段,归属组,规格文本,数量值,订单编号,结算金额\n"
        "出库完成,A组,5个装,2,O-001,10\n"
        "出库完成,A组,5个装,1,O-001,20\n"
        "出库完成,B组,3个装,4,O-002,30\n"
    )
    return csv_text.encode("utf-8")


def _build_rule_payload(dataset_id: str):
    return {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
            {"logical_name": "结算金额", "source_column": "结算金额", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "阶段", "operator": "equals", "value": "出库完成"}],
        "group_by": ["分组"],
        "derived_fields": [
            {
                "name": "提取量",
                "operation": "multiply",
                "operands": [
                    {"type": "extract_number", "field": "规格文本", "value": None},
                    {"type": "field", "field": "数量值", "value": None},
                ],
            }
        ],
        "aggregations": [{"name": "提取量汇总", "field": "提取量", "operation": "sum"}],
        "requires_confirmation": False,
        "export_mode": "summary_with_extract",
        "extract_row_scope": "matched_only",
        "extra_extract_fields": ["结算金额"],
    }


def test_extract_template_crud_round_trip(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=_FakeAiService()))
    payload = {
        "name": "提取模板A",
        "remember_last_used": True,
        "columns": [
            {
                "field_key": "提取量",
                "field_kind": "derived_field",
                "display_name": "最终双数",
                "enabled": True,
                "order": 0,
            },
            {
                "field_key": "规格文本",
                "field_kind": "logical_field",
                "display_name": "原规格",
                "enabled": True,
                "order": 1,
            },
        ],
    }

    create_response = client.post("/api/extract-templates", json=payload)
    assert create_response.status_code == 200
    template_id = create_response.json()["id"]

    list_response = client.get("/api/extract-templates")
    assert list_response.status_code == 200
    assert any(item["name"] == "提取模板A" for item in list_response.json())

    detail_response = client.get(f"/api/extract-templates/{template_id}")
    assert detail_response.status_code == 200
    assert detail_response.json()["columns"][0]["display_name"] == "最终双数"

    rename_response = client.patch(f"/api/extract-templates/{template_id}", json={"name": "提取模板B"})
    assert rename_response.status_code == 200
    assert rename_response.json()["name"] == "提取模板B"

    delete_response = client.delete(f"/api/extract-templates/{template_id}")
    assert delete_response.status_code == 200
    assert delete_response.json() == {"status": "deleted", "id": template_id}


def test_validate_uses_extract_column_configs_for_order_headers_and_missing_status(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=_FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    payload = _build_rule_payload(dataset_id)
    payload["extract_template_id"] = "template-1"
    payload["extract_column_configs"] = [
        {
            "field_key": "提取量",
            "field_kind": "derived_field",
            "display_name": "最终双数",
            "enabled": True,
            "order": 0,
        },
        {
            "field_key": "不存在字段",
            "field_kind": "logical_field",
            "display_name": "缺失列",
            "enabled": True,
            "order": 1,
        },
        {
            "field_key": "规格文本",
            "field_kind": "logical_field",
            "display_name": "原规格",
            "enabled": True,
            "order": 2,
        },
        {
            "field_key": "阶段",
            "field_kind": "logical_field",
            "display_name": "阶段",
            "enabled": False,
            "order": 3,
        },
        {
            "field_key": "分组",
            "field_kind": "logical_field",
            "display_name": "分组",
            "enabled": False,
            "order": 4,
        },
        {
            "field_key": "数量值",
            "field_kind": "logical_field",
            "display_name": "数量值",
            "enabled": False,
            "order": 5,
        },
        {
            "field_key": "结算金额",
            "field_kind": "logical_field",
            "display_name": "金额",
            "enabled": False,
            "order": 6,
        },
    ]

    response = client.post("/api/rules/validate", json=payload)

    assert response.status_code == 200
    result = response.json()
    assert result["extract_template_id"] == "template-1"
    assert result["extract_field_names"] == ["最终双数", "原规格"]
    assert result["extract_preview_rows"][0] == {"最终双数": 10, "原规格": "5个装"}
    assert any(column["source_status"] == "missing" and column["display_name"] == "缺失列" for column in result["extract_columns"])
    assert any(column["source_status"] == "available" and column["display_name"] == "最终双数" for column in result["extract_columns"])


def test_execute_writes_extract_headers_using_custom_display_names(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=_FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    payload = _build_rule_payload(dataset_id)
    payload["export_mode"] = "extract_only"
    payload["extract_column_configs"] = [
        {
            "field_key": "规格文本",
            "field_kind": "logical_field",
            "display_name": "原规格",
            "enabled": True,
            "order": 0,
        },
        {
            "field_key": "提取量",
            "field_kind": "derived_field",
            "display_name": "最终双数",
            "enabled": True,
            "order": 1,
        },
        {
            "field_key": "阶段",
            "field_kind": "logical_field",
            "display_name": "阶段",
            "enabled": False,
            "order": 2,
        },
        {
            "field_key": "分组",
            "field_kind": "logical_field",
            "display_name": "分组",
            "enabled": False,
            "order": 3,
        },
        {
            "field_key": "数量值",
            "field_kind": "logical_field",
            "display_name": "数量值",
            "enabled": False,
            "order": 4,
        },
        {
            "field_key": "结算金额",
            "field_kind": "logical_field",
            "display_name": "金额",
            "enabled": False,
            "order": 5,
        },
    ]

    response = client.post("/api/rules/execute", json=payload)

    assert response.status_code == 200
    workbook = load_workbook(filename=BytesIO(response.content))
    extract_rows = list(workbook["字段提取表"].iter_rows(values_only=True))
    assert extract_rows[0] == ("原规格", "最终双数")
    assert extract_rows[1] == ("5个装", 10)
