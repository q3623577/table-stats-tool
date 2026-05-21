from pathlib import Path

import httpx

from table_stats_tool.ai import OpenAICompatibleAiService
from table_stats_tool.default_templates import build_default_templates
from table_stats_tool.models import AiSettings
from table_stats_tool.storage import LocalStorage


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_openai_compatible_ai_service_uses_extended_timeout(monkeypatch, tmp_path):
    captured = {}

    def fake_post(url, headers, json, timeout):
        captured["timeout"] = timeout
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"natural_language_request":"统计已发货","field_mappings":[],"filters":[],"group_by":[],"derived_fields":[],"aggregations":[]}'
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    storage = LocalStorage(Path(tmp_path))
    storage.save_ai_settings(AiSettings(base_url="https://api.example.com", api_key="test-key", model="test-model"))

    service = OpenAICompatibleAiService(storage)
    result = service.generate_rule("统计已发货", ["订单状态"], [{"订单状态": "已发货"}])

    assert result.natural_language_request == "统计已发货"
    assert captured["timeout"] == 120.0


def test_openai_compatible_ai_service_normalizes_common_english_business_names(monkeypatch, tmp_path):
    def fake_post(url, headers, json, timeout):
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                "{"
                                "\"natural_language_request\":\"统计已发货\","
                                "\"field_mappings\":["
                                "{\"logical_name\":\"order_status\",\"source_column\":\"订单状态\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"merchant_sku\",\"source_column\":\"商家编码-商品维度\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"product_spec\",\"source_column\":\"商品规格\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"product_quantity\",\"source_column\":\"商品数量(件)\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"merchant_received_amount\",\"source_column\":\"商家实收金额(元)\",\"confidence\":1.0,\"confirmed\":true}"
                                "],"
                                "\"filters\":[{\"field\":\"order_status\",\"operator\":\"contains\",\"value\":\"已发货\"}],"
                                "\"group_by\":[\"merchant_sku\"],"
                                "\"derived_fields\":[{\"name\":\"sales_pairs\",\"operation\":\"multiply\",\"operands\":[{\"type\":\"extract_number\",\"field\":\"product_spec\"},{\"type\":\"field\",\"field\":\"product_quantity\"}]}],"
                                "\"aggregations\":["
                                "{\"name\":\"销售双数\",\"field\":\"sales_pairs\",\"operation\":\"sum\"},"
                                "{\"name\":\"销售额\",\"field\":\"merchant_received_amount\",\"operation\":\"sum\"}"
                                "]"
                                "}"
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    storage = LocalStorage(Path(tmp_path))
    storage.save_ai_settings(AiSettings(base_url="https://api.example.com", api_key="test-key", model="test-model"))

    service = OpenAICompatibleAiService(storage)
    result = service.generate_rule("统计已发货", ["订单状态"], [{"订单状态": "已发货"}])

    assert [mapping.logical_name for mapping in result.field_mappings] == [
        "订单状态",
        "商家编码-商品维度",
        "商品规格",
        "商品数量",
        "商家实收",
    ]
    assert result.filters[0].field == "订单状态"
    assert result.group_by == ["商家编码-商品维度"]
    assert result.derived_fields[0].name == "销售双数"
    assert result.derived_fields[0].operands[0].field == "商品规格"
    assert result.derived_fields[0].operands[1].field == "商品数量"
    assert result.aggregations[0].field == "销售双数"
    assert result.aggregations[1].field == "商家实收"


def test_openai_compatible_ai_service_preserves_arbitrary_custom_field_names(monkeypatch, tmp_path):
    def fake_post(url, headers, json, timeout):
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                "{"
                                "\"natural_language_request\":\"统计出库完成\","
                                "\"field_mappings\":["
                                "{\"logical_name\":\"阶段状态\",\"source_column\":\"阶段\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"分组\",\"source_column\":\"归属组\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"金额字段\",\"source_column\":\"结算金额\",\"confidence\":1.0,\"confirmed\":true}"
                                "],"
                                "\"filters\":[{\"field\":\"阶段状态\",\"operator\":\"equals\",\"value\":\"出库完成\"}],"
                                "\"group_by\":[\"分组\"],"
                                "\"derived_fields\":[],"
                                "\"aggregations\":[{\"name\":\"金额汇总\",\"field\":\"金额字段\",\"operation\":\"sum\"}]"
                                "}"
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    storage = LocalStorage(Path(tmp_path))
    storage.save_ai_settings(AiSettings(base_url="https://api.example.com", api_key="test-key", model="test-model"))

    service = OpenAICompatibleAiService(storage)
    result = service.generate_rule("统计出库完成", ["阶段"], [{"阶段": "出库完成"}])

    assert [mapping.logical_name for mapping in result.field_mappings] == ["阶段状态", "分组", "金额字段"]
    assert result.filters[0].field == "阶段状态"
    assert result.group_by == ["分组"]
    assert result.aggregations[0].field == "金额字段"


def test_openai_compatible_ai_service_sets_spec_quantity_profile_for_sales_pairs(monkeypatch, tmp_path):
    def fake_post(url, headers, json, timeout):
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                "{"
                                "\"natural_language_request\":\"统计已发货\","
                                "\"field_mappings\":["
                                "{\"logical_name\":\"product_spec\",\"source_column\":\"商品规格\",\"confidence\":1.0,\"confirmed\":true},"
                                "{\"logical_name\":\"product_quantity\",\"source_column\":\"商品数量(件)\",\"confidence\":1.0,\"confirmed\":true}"
                                "],"
                                "\"filters\":[],"
                                "\"group_by\":[],"
                                "\"derived_fields\":["
                                "{\"name\":\"sales_pairs\",\"operation\":\"multiply\",\"operands\":["
                                "{\"type\":\"extract_number\",\"field\":\"product_spec\"},"
                                "{\"type\":\"field\",\"field\":\"product_quantity\"}"
                                "]}"
                                "],"
                                "\"aggregations\":[{\"name\":\"销售双数\",\"field\":\"sales_pairs\",\"operation\":\"sum\"}]"
                                "}"
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    storage = LocalStorage(Path(tmp_path))
    storage.save_ai_settings(AiSettings(base_url="https://api.example.com", api_key="test-key", model="test-model"))

    service = OpenAICompatibleAiService(storage)
    result = service.generate_rule("统计已发货", ["商品规格", "商品数量(件)"], [{"商品规格": "2双+3双", "商品数量(件)": 1}])

    operand = result.derived_fields[0].operands[0]
    assert operand.field == "商品规格"
    assert operand.parser_profile == "spec_quantity"
    assert operand.target_unit == "双"


def test_default_template_uses_spec_quantity_parser_for_pair_count():
    template = build_default_templates()[0]
    operand = template.derived_fields[0].operands[0]

    assert operand.field == "商品规格"
    assert operand.parser_profile == "spec_quantity"
    assert operand.target_unit == "双"
