from datetime import datetime
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from table_stats_tool.main import app, create_app
from table_stats_tool.models import RuleDraftResponse


class FakeAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):
        return RuleDraftResponse(
            natural_language_request=natural_language_request,
            field_mappings=[
                {
                    "logical_name": "订单状态",
                    "source_column": "状态",
                    "confidence": 0.61,
                    "confirmed": False,
                    "reasoning": "列名接近但样例还不够稳定",
                },
                {
                    "logical_name": "商家编码",
                    "source_column": "商家编码",
                    "confidence": 0.99,
                    "confirmed": True,
                    "reasoning": "列名直接匹配",
                },
            ],
            filters=[{"field": "订单状态", "operator": "equals", "value": "已发货"}],
            group_by=["商家编码", "商品"],
            derived_fields=[
                {
                    "name": "销售双数",
                    "operation": "multiply",
                    "operands": [
                        {"type": "extract_number", "field": "商品规格"},
                        {"type": "field", "field": "商品数量"},
                    ],
                }
            ],
            aggregations=[
                {"name": "销售双数", "field": "销售双数", "operation": "sum"},
                {"name": "销售额", "field": "商家实收", "operation": "sum"},
            ],
            requires_confirmation=True,
        )


class TimeoutAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):
        raise httpx.ReadTimeout("The read operation timed out")


def _build_csv_bytes():
    csv_text = (
        "状态,商家编码,商品名称,商品规格,商品数量,商家实收\n"
        "已发货,M1,跑鞋A,10双/箱,3,120.5\n"
        "待发货,M1,跑鞋A,10双/箱,4,99\n"
        "已发货,M2,凉鞋B,6双,2,55\n"
    )
    return csv_text.encode("utf-8")


def _build_generic_csv_bytes():
    csv_text = (
        "阶段,归属组,规格文本,数量值,订单编号,结算金额\n"
        "出库完成,A组,5个装,2,O-001,10\n"
        "出库完成,A组,5个装,1,O-001,20\n"
        "出库完成,B组,3个装,4,O-002,30\n"
    )
    return csv_text.encode("utf-8")


def _build_sparse_dimension_xlsx_bytes():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["订单号", "支付时间", "金额"])
    sheet.append(["A001", datetime(2026, 3, 31, 22, 58, 23), 8.99])
    sheet.append(["A002", datetime(2026, 4, 1, 10, 5, 0), 19.5])

    buffer = BytesIO()
    workbook.save(buffer)
    source = BytesIO(buffer.getvalue())
    patched = BytesIO()

    with ZipFile(source, "r") as reader, ZipFile(patched, "w") as writer:
        for info in reader.infolist():
            data = reader.read(info.filename)
            if info.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                text = re.sub(r'<dimension ref="[^"]+"', '<dimension ref="A1:XFD1048576"', text, count=1)
                data = text.encode("utf-8")
            writer.writestr(info, data)

    return patched.getvalue()


def _build_valid_rule_payload(dataset_id: str):
    return {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "订单状态", "source_column": "状态", "confidence": 1.0, "confirmed": True},
            {"logical_name": "商家编码", "source_column": "商家编码", "confidence": 1.0, "confirmed": True},
            {"logical_name": "商品", "source_column": "商品名称", "confidence": 1.0, "confirmed": True},
            {"logical_name": "商品规格", "source_column": "商品规格", "confidence": 1.0, "confirmed": True},
            {"logical_name": "商品数量", "source_column": "商品数量", "confidence": 1.0, "confirmed": True},
            {"logical_name": "商家实收", "source_column": "商家实收", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "订单状态", "operator": "equals", "value": "已发货"}],
        "group_by": ["商家编码", "商品"],
        "derived_fields": [
            {
                "name": "销售双数",
                "operation": "multiply",
                "operands": [
                    {"type": "extract_number", "field": "商品规格", "value": None},
                    {"type": "field", "field": "商品数量", "value": None},
                ],
            }
        ],
        "aggregations": [
            {"name": "销售双数", "field": "销售双数", "operation": "sum"},
            {"name": "销售额", "field": "商家实收", "operation": "sum"},
        ],
        "requires_confirmation": False,
    }


def test_upload_preview_and_ai_settings_round_trip(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    page_response = client.get("/")
    assert page_response.status_code == 200
    assert "配置向导" in page_response.text
    assert "执行前检查" in page_response.text
    assert "默认模板" in page_response.text

    response = client.post("/api/files/upload", files={"file": ("orders.csv", _build_csv_bytes(), "text/csv")})
    assert response.status_code == 200
    payload = response.json()
    assert payload["columns"] == ["状态", "商家编码", "商品名称", "商品规格", "商品数量", "商家实收"]
    assert payload["preview_rows"][0]["状态"] == "已发货"
    assert payload["dataset_id"]

    settings_response = client.put(
        "/api/settings/ai",
        json={"base_url": "https://example.test/v1", "api_key": "demo-key", "model": "demo-model"},
    )
    assert settings_response.status_code == 200
    assert settings_response.json()["model"] == "demo-model"

    fetch_response = client.get("/api/settings/ai")
    assert fetch_response.status_code == 200
    assert fetch_response.json() == {
        "base_url": "https://example.test/v1",
        "api_key": "demo-key",
        "model": "demo-model",
    }


def test_default_app_serves_home_page():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "表格统计工具" in response.text


def test_generate_rule_requires_confirmation_and_execute_exports_excel(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("orders.csv", _build_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    draft_response = client.post(
        "/api/rules/generate",
        json={"dataset_id": dataset_id, "natural_language_request": "统计已发货的销售双数和销售额"},
    )
    assert draft_response.status_code == 200
    draft_payload = draft_response.json()
    assert draft_payload["requires_confirmation"] is True
    assert draft_payload["field_mappings"][0]["confirmed"] is False

    blocked_response = client.post("/api/rules/execute", json=draft_payload)
    assert blocked_response.status_code == 400
    assert "尚未确认" in blocked_response.json()["detail"]

    execute_response = client.post("/api/rules/execute", json=_build_valid_rule_payload(dataset_id))
    assert execute_response.status_code == 200
    assert execute_response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    workbook = load_workbook(filename=BytesIO(execute_response.content))
    assert workbook.sheetnames == ["统计结果", "校验明细", "规则校验"]
    summary_sheet = workbook["统计结果"]
    assert summary_sheet["A2"].value == "M1"
    assert summary_sheet["C2"].value == 30
    assert summary_sheet["D2"].value == 120.5
    assert workbook["规则校验"]["A2"].value == "总行数"


def test_validate_endpoint_returns_blocking_errors_and_preview(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    invalid_rule = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "阶段", "operator": "equals", "value": "出库完成"}],
        "group_by": ["分组"],
        "derived_fields": [],
        "aggregations": [{"name": "金额合计", "field": "结算金额", "operation": "sum"}],
        "requires_confirmation": False,
    }

    response = client.post("/api/rules/validate", json=invalid_rule)

    assert response.status_code == 200
    payload = response.json()
    assert "聚合字段未映射：结算金额" in payload["blocking_errors"]
    assert payload["summary_preview"] == []


def test_validate_endpoint_returns_warning_and_derived_samples(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
            {"logical_name": "订单编号", "source_column": "订单编号", "confidence": 1.0, "confirmed": True},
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
        "aggregations": [
            {"name": "单量", "field": "订单编号", "operation": "count_distinct"},
            {"name": "金额", "field": "结算金额", "operation": "sum"},
            {"name": "提取量", "field": "提取量", "operation": "sum"},
        ],
        "requires_confirmation": False,
    }

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocking_errors"] == []
    assert payload["stats"]["matched_rows"] == 3
    assert payload["summary_preview"][0]["分组"] == "A组"
    assert payload["derived_field_samples"][0]["来源字段"] == "规格文本 × 数量值"
    assert payload["derived_field_samples"][0]["计算表达式"] == "5 × 2"
    assert payload["derived_field_samples"][0]["提取方式"] == "规格文本: 数量单位；数量值: 原始字段"


def test_validate_endpoint_preserves_decimal_precision_without_float_artifacts(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    csv_text = "分组,金额\nA,0.1\nA,0.2\n"
    upload_response = client.post("/api/files/upload", files={"file": ("decimal.csv", csv_text.encode("utf-8"), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "分组", "source_column": "分组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "金额", "source_column": "金额", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [],
        "group_by": ["分组"],
        "derived_fields": [],
        "aggregations": [{"name": "实收金额", "field": "金额", "operation": "sum"}],
        "requires_confirmation": False,
    }

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary_preview"] == [{"分组": "A", "实收金额": 0.3}]


def test_validate_endpoint_preserves_high_precision_decimal_values(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    csv_text = "分组,金额\nA,0.123456789123\nA,0.000000000001\n"
    upload_response = client.post("/api/files/upload", files={"file": ("decimal.csv", csv_text.encode("utf-8"), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "分组", "source_column": "分组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "金额", "source_column": "金额", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [],
        "group_by": ["分组"],
        "derived_fields": [],
        "aggregations": [{"name": "实收金额", "field": "金额", "operation": "sum"}],
        "requires_confirmation": False,
    }

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary_preview"] == [{"分组": "A", "实收金额": 0.123456789124}]


def test_generate_rule_returns_readable_timeout_error_for_slow_ai(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=TimeoutAiService()), raise_server_exceptions=False)
    upload_response = client.post("/api/files/upload", files={"file": ("orders.csv", _build_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    response = client.post(
        "/api/rules/generate",
        json={"dataset_id": dataset_id, "natural_language_request": "统计订单状态是已发货的数据"},
    )

    assert response.status_code == 504
    assert "超时" in response.json()["detail"]


def test_execute_supports_generic_custom_rules_and_count_distinct(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "统计出库完成数据，按归属组分组，输出单量、行数、金额和提取量。",
        "field_mappings": [
            {"logical_name": "阶段状态", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
            {"logical_name": "订单编号", "source_column": "订单编号", "confidence": 1.0, "confirmed": True},
            {"logical_name": "结算金额", "source_column": "结算金额", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "阶段状态", "operator": "equals", "value": "出库完成"}],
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
        "aggregations": [
            {"name": "单量", "field": "订单编号", "operation": "count_distinct"},
            {"name": "行数", "field": "订单编号", "operation": "count"},
            {"name": "金额", "field": "结算金额", "operation": "sum"},
            {"name": "提取量", "field": "提取量", "operation": "sum"},
        ],
        "requires_confirmation": False,
    }

    execute_response = client.post("/api/rules/execute", json=rule_payload)
    assert execute_response.status_code == 200

    workbook = load_workbook(filename=BytesIO(execute_response.content))
    summary_rows = list(workbook["统计结果"].iter_rows(values_only=True))
    assert summary_rows == [
        ("分组", "单量", "行数", "金额", "提取量"),
        ("A组", 1, 2, 30, 15),
        ("B组", 1, 1, 30, 12),
    ]


def test_templates_can_be_saved_listed_and_loaded(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    template_payload = {
        "name": "已发货销售汇总",
        "natural_language_request": "统计已发货销售额",
        "field_mappings": [
            {"logical_name": "订单状态", "source_column": "状态", "confidence": 0.9, "confirmed": True}
        ],
        "filters": [{"field": "订单状态", "operator": "equals", "value": "已发货"}],
        "group_by": ["商家编码"],
        "derived_fields": [],
        "aggregations": [{"name": "销售额", "field": "商家实收", "operation": "sum"}],
        "requires_confirmation": False,
    }

    create_response = client.post("/api/templates", json=template_payload)
    assert create_response.status_code == 200
    template_id = create_response.json()["id"]

    list_response = client.get("/api/templates")
    assert list_response.status_code == 200
    assert any(template["name"] == "已发货销售汇总" for template in list_response.json())

    get_response = client.get(f"/api/templates/{template_id}")
    assert get_response.status_code == 200
    assert get_response.json()["natural_language_request"] == "统计已发货销售额"

    rename_response = client.patch(f"/api/templates/{template_id}", json={"name": "重命名模板"})
    assert rename_response.status_code == 200
    assert rename_response.json()["name"] == "重命名模板"

    delete_response = client.delete(f"/api/templates/{template_id}")
    assert delete_response.status_code == 200
    assert delete_response.json() == {"status": "deleted", "id": template_id}

    missing_response = client.get(f"/api/templates/{template_id}")
    assert missing_response.status_code == 404


def test_home_page_renders_wizard_without_natural_language_entry(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    response = client.get("/")

    assert response.status_code == 200
    assert 'id="requestInput"' not in response.text
    assert 'id="generateButton"' not in response.text
    assert 'data-step="upload"' in response.text
    assert 'data-step="validation"' in response.text


def test_rule_editor_script_supports_wizard_and_validation_flow():
    app_js = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "app.js").read_text(encoding="utf-8")

    assert "const STEPS =" in app_js
    assert 'await fetch("/api/rules/validate"' in app_js
    assert "goToStep(STEPS.mapping)" in app_js
    assert "renderValidationReport()" in app_js
    assert "validateButton.addEventListener" in app_js
    assert "showUploadedPreview(payload)" in app_js
    assert "formatDisplayValue(value)" in app_js


def test_styles_define_wizard_layout():
    styles_css = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "styles.css").read_text(encoding="utf-8")

    assert ".wizard-shell" in styles_css
    assert ".wizard-shell > *" in styles_css
    assert ".stepper" in styles_css
    assert ".wizard-step" in styles_css
    assert ".validation-grid" in styles_css
    assert ".issue-list" in styles_css
    assert ".validation-grid > *" in styles_css
    assert ".wizard-step > *" in styles_css
    assert ".inner-panel" in styles_css
    assert "overflow-x: auto;" in styles_css


def test_upload_excel_with_datetime_cells_succeeds(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["订单号", "支付时间", "金额"])
    sheet.append(["A001", datetime(2026, 3, 31, 22, 58, 23), 8.99])
    buffer = BytesIO()
    workbook.save(buffer)

    response = client.post(
        "/api/files/upload",
        files={"file": ("orders.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["columns"] == ["订单号", "支付时间", "金额"]
    assert payload["preview_rows"][0]["支付时间"] == "2026-03-31 22:58:23"


def test_upload_excel_with_broken_dimension_metadata_still_succeeds(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))

    response = client.post(
        "/api/files/upload",
        files={"file": ("broken-dimension.xlsx", _build_sparse_dimension_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["columns"] == ["订单号", "支付时间", "金额"]
    assert len(payload["preview_rows"]) == 2
    assert payload["preview_rows"][1]["金额"] == 19.5
