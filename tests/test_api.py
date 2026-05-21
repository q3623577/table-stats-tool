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

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        return None


class CountingSpecAiService(FakeAiService):
    def __init__(self):
        self.spec_calls = []

    def suggest_spec_quantity(self, raw_text, normalized_text, target_unit):
        self.spec_calls.append((raw_text, normalized_text, target_unit))
        return {
            "resolved_value": 2,
            "confidence": "medium",
            "reasoning": f"AI 建议 {raw_text} 解析为 2 {target_unit}",
        }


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


def _build_spec_quantity_rule_payload(dataset_id: str, spec_text: str, quantity: int = 1):
    return {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "分组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [],
        "group_by": ["分组"],
        "derived_fields": [
            {
                "name": "双数",
                "operation": "multiply",
                "operands": [
                    {
                        "type": "extract_number",
                        "field": "规格文本",
                        "value": None,
                        "parser_profile": "spec_quantity",
                        "target_unit": "双",
                    },
                    {"type": "field", "field": "数量值", "value": None},
                ],
            }
        ],
        "aggregations": [{"name": "双数", "field": "双数", "operation": "sum"}],
        "requires_confirmation": False,
        "spec_text": spec_text,
        "quantity": quantity,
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
    assert payload["total_rows"] == 3
    assert "parse" in payload["timings_ms"]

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
    assert payload["preview_total_count"] == 3
    assert payload["summary_total_count"] == 2
    assert payload["derived_sample_total_count"] >= 1
    assert payload["derived_field_samples"][0]["来源字段"] == "规格文本 × 数量值"
    assert payload["derived_field_samples"][0]["计算表达式"] == "5 × 2"
    assert payload["derived_field_samples"][0]["提取方式"] == "规格文本: 数量单位；数量值: 原始字段"


def test_validate_reuses_cached_rule_evaluation_and_execute_reuses_validation_cache(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "结算金额", "source_column": "结算金额", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "阶段", "operator": "equals", "value": "出库完成"}],
        "group_by": ["分组"],
        "derived_fields": [],
        "aggregations": [{"name": "金额", "field": "结算金额", "operation": "sum"}],
        "requires_confirmation": False,
    }

    first_validate = client.post("/api/rules/validate", json=rule_payload)
    second_validate = client.post("/api/rules/validate", json=rule_payload)
    execute_response = client.post("/api/rules/execute", json=rule_payload)

    assert first_validate.status_code == 200
    assert second_validate.status_code == 200
    assert first_validate.json()["cache_hit"] is False
    assert second_validate.json()["cache_hit"] is True
    assert execute_response.status_code == 200
    assert execute_response.headers["X-Table-Stats-Cache"] == "hit"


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


def test_validate_returns_extract_preview_and_fields(tmp_path):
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
        "aggregations": [{"name": "金额", "field": "结算金额", "operation": "sum"}],
        "requires_confirmation": False,
        "export_mode": "summary_with_extract",
        "extract_row_scope": "matched_only",
        "extra_extract_fields": ["结算金额"],
    }

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert payload["extract_total_rows"] == 3
    assert payload["extract_field_names"] == ["阶段", "分组", "结算金额", "规格文本", "数量值", "提取量"]
    assert payload["extract_preview_rows"][0] == {
        "阶段": "出库完成",
        "分组": "A组",
        "结算金额": 10,
        "规格文本": "5个装",
        "数量值": 2,
        "提取量": 10,
    }


def test_validate_blocks_unknown_extra_extract_fields(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [],
        "group_by": [],
        "derived_fields": [],
        "aggregations": [],
        "requires_confirmation": False,
        "export_mode": "extract_only",
        "extract_row_scope": "all_rows",
        "extra_extract_fields": ["不存在字段"],
    }

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert "不存在的补充字段" in payload["blocking_errors"][0]


def test_execute_supports_extract_only_mode_without_aggregations(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
        ],
        "filters": [{"field": "阶段", "operator": "equals", "value": "出库完成"}],
        "group_by": [],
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
        "aggregations": [],
        "requires_confirmation": False,
        "export_mode": "extract_only",
        "extract_row_scope": "all_rows",
        "extra_extract_fields": [],
    }

    execute_response = client.post("/api/rules/execute", json=rule_payload)

    assert execute_response.status_code == 200
    workbook = load_workbook(filename=BytesIO(execute_response.content))
    assert workbook.sheetnames == ["字段提取表", "规则校验"]
    extract_rows = list(workbook["字段提取表"].iter_rows(values_only=True))
    assert extract_rows == [
        ("阶段", "规格文本", "数量值", "提取量"),
        ("出库完成", "5个装", 2, 10),
        ("出库完成", "5个装", 1, 5),
        ("出库完成", "3个装", 4, 12),
    ]


def test_execute_supports_summary_with_extract_sheet(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    upload_response = client.post("/api/files/upload", files={"file": ("generic.csv", _build_generic_csv_bytes(), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = {
        "dataset_id": dataset_id,
        "natural_language_request": "",
        "field_mappings": [
            {"logical_name": "阶段状态", "source_column": "阶段", "confidence": 1.0, "confirmed": True},
            {"logical_name": "分组", "source_column": "归属组", "confidence": 1.0, "confirmed": True},
            {"logical_name": "规格文本", "source_column": "规格文本", "confidence": 1.0, "confirmed": True},
            {"logical_name": "数量值", "source_column": "数量值", "confidence": 1.0, "confirmed": True},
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
        "aggregations": [{"name": "提取量汇总", "field": "提取量", "operation": "sum"}],
        "requires_confirmation": False,
        "export_mode": "summary_with_extract",
        "extract_row_scope": "matched_only",
        "extra_extract_fields": ["结算金额"],
    }

    execute_response = client.post("/api/rules/execute", json=rule_payload)

    assert execute_response.status_code == 200
    workbook = load_workbook(filename=BytesIO(execute_response.content))
    assert workbook.sheetnames == ["统计结果", "校验明细", "字段提取表", "规则校验"]
    extract_rows = list(workbook["字段提取表"].iter_rows(values_only=True))
    assert extract_rows[0] == ("阶段状态", "分组", "规格文本", "数量值", "提取量", "结算金额")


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
    assert 'id="baseUrlInput"' in response.text
    assert 'id="apiKeyInput"' in response.text
    assert 'id="modelInput"' in response.text
    assert 'id="saveSettingsButton"' in response.text
    assert 'data-step="upload"' in response.text
    assert 'data-step="validation"' in response.text
    assert 'id="exportModeSelect"' in response.text
    assert 'id="extractPreviewTable"' in response.text
    assert 'id="extractFieldChoices"' in response.text
    assert 'id="selectedExtractFields"' in response.text
    assert 'id="extractTemplateSelect"' in response.text
    assert 'id="applyExtractTemplateButton"' in response.text
    assert 'id="saveExtractTemplateButton"' in response.text
    assert 'id="renameExtractTemplateButton"' in response.text
    assert 'id="deleteExtractTemplateButton"' in response.text


def test_rule_editor_script_supports_wizard_and_validation_flow():
    app_js = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "app.js").read_text(encoding="utf-8")

    assert "const STEPS =" in app_js
    assert 'await fetch("/api/rules/validate"' in app_js
    assert "goToStep(STEPS.mapping)" in app_js
    assert "renderValidationReport()" in app_js
    assert "validateButton.addEventListener" in app_js
    assert "showUploadedPreview(payload)" in app_js
    assert "formatDisplayValue(value)" in app_js
    assert "syncCurrentStepFromEditor()" in app_js
    assert "renderCurrentStep()" in app_js
    assert "cache_hit" in app_js
    assert "extract_row_scope" in app_js
    assert "renderValidationControls()" in app_js
    assert "buildAutoExtractFieldNames()" in app_js
    assert "loadExtractTemplates()" in app_js
    assert "applyExtractTemplateRecord" in app_js
    assert "renderExtractTemplateControls()" in app_js
    assert "data-kind='extract-column-enabled'" in app_js
    assert "data-kind='selected-extract-column-row'" in app_js
    assert "extract-column-chip" in app_js
    assert "data-kind='extract-chip-editor'" in app_js
    assert "\"dblclick\"" in app_js
    assert "currentExportOptions.extract_column_configs?.length" in app_js
    assert "report.extract_columns?.length && !hasLocalExtractColumnEdits" in app_js
    assert "模板已创建，但刷新模板列表失败" in app_js
    assert "模板已创建，但记住最近模板失败" in app_js
    assert "throwOnError = false" in app_js
    assert 'source_column: "原始列"' in app_js
    assert 'draggable="true"' in app_js
    assert "????" not in app_js


def test_rule_editor_script_guards_missing_settings_controls():
    app_js = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "app.js").read_text(encoding="utf-8")

    assert "saveSettingsButton?.addEventListener" in app_js
    assert "if (!baseUrlInput || !apiKeyInput || !modelInput || !settingsStatus)" in app_js


def test_styles_define_wizard_layout():
    styles_css = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "styles.css").read_text(encoding="utf-8")

    assert ".wizard-shell" in styles_css
    assert ".wizard-shell > *" in styles_css
    assert ".stepper" in styles_css
    assert ".wizard-step" in styles_css
    assert ".validation-grid" in styles_css
    assert ".issue-list" in styles_css
    assert ".validation-grid > *" in styles_css
    assert ".extract-column-chip" in styles_css
    assert "flex-wrap: wrap;" in styles_css
    assert ".wizard-step > *" in styles_css
    assert ".inner-panel" in styles_css
    assert "overflow-x: auto;" in styles_css
    assert ".choice-grid" in styles_css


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


def test_validate_returns_aggregated_spec_parse_issues_and_ai_suggestion_once_per_unique_text(tmp_path):
    ai_service = CountingSpecAiService()
    client = TestClient(create_app(tmp_path, ai_service=ai_service))
    client.put(
        "/api/settings/ai",
        json={"base_url": "https://example.test/v1", "api_key": "demo-key", "model": "demo-model"},
    )
    rows = "\n".join(["完成,A,2*双,1"] * 100)
    csv_text = f"阶段,分组,规格文本,数量值\n{rows}\n"
    upload_response = client.post("/api/files/upload", files={"file": ("specs.csv", csv_text.encode("utf-8"), "text/csv")})
    dataset_id = upload_response.json()["dataset_id"]

    rule_payload = _build_spec_quantity_rule_payload(dataset_id, "2*双")
    rule_payload.pop("spec_text")
    rule_payload.pop("quantity")

    response = client.post("/api/rules/validate", json=rule_payload)

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["spec_parse_issues"]) == 1
    assert payload["spec_parse_issues"][0]["raw_text"] == "2*双"
    assert payload["spec_parse_issues"][0]["occurrence_count"] == 100
    assert payload["spec_parse_issues"][0]["confidence"] == "low"
    assert payload["spec_parse_issues"][0]["ai_suggestion"] == {
        "resolved_value": 2,
        "confidence": "medium",
        "reasoning": "AI 建议 2*双 解析为 2 双",
    }
    assert len(ai_service.spec_calls) == 1

    execute_response = client.post("/api/rules/execute", json=rule_payload)
    assert execute_response.status_code == 200
    assert len(ai_service.spec_calls) == 1


def test_confirmed_spec_memory_is_reused_across_reuploads(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=FakeAiService()))
    csv_text = "阶段,分组,规格文本,数量值\n完成,A,2*双,3\n"

    first_upload = client.post("/api/files/upload", files={"file": ("specs.csv", csv_text.encode("utf-8"), "text/csv")})
    first_dataset_id = first_upload.json()["dataset_id"]
    first_rule_payload = _build_spec_quantity_rule_payload(first_dataset_id, "2*双", 3)
    first_rule_payload.pop("spec_text")
    first_rule_payload.pop("quantity")

    first_validate = client.post("/api/rules/validate", json=first_rule_payload)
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
                    "source": "user_confirmed",
                }
            ]
        },
    )
    assert confirm_response.status_code == 200

    second_upload = client.post("/api/files/upload", files={"file": ("specs-again.csv", csv_text.encode("utf-8"), "text/csv")})
    second_dataset_id = second_upload.json()["dataset_id"]
    second_rule_payload = _build_spec_quantity_rule_payload(second_dataset_id, "2*双", 3)
    second_rule_payload.pop("spec_text")
    second_rule_payload.pop("quantity")

    second_validate = client.post("/api/rules/validate", json=second_rule_payload)
    assert second_validate.status_code == 200
    second_payload = second_validate.json()
    assert second_payload["spec_parse_issues"] == []
    assert second_payload["summary_preview"] == [{"分组": "A", "双数": 6}]


def test_templates_and_validation_home_include_spec_issue_support():
    index_html = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "index.html").read_text(encoding="utf-8")
    app_js = (Path(__file__).resolve().parents[1] / "src" / "table_stats_tool" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="specIssueList"' in index_html
    assert "await fetch(\"/api/spec-memory/confirm\"" in app_js
    assert "renderSpecParseIssues" in app_js
