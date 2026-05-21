from __future__ import annotations

from table_stats_tool.models import TemplateCreate


DEFAULT_TEMPLATE_NAME = "拼多多袜子月度统计"


def build_default_templates() -> list[TemplateCreate]:
    return [
        TemplateCreate(
            name=DEFAULT_TEMPLATE_NAME,
            dataset_id=None,
            natural_language_request="",
            field_mappings=[
                {
                    "logical_name": "订单状态",
                    "source_column": "订单状态",
                    "confidence": 1.0,
                    "confirmed": True,
                    "reasoning": "",
                },
                {
                    "logical_name": "商品数量(件)",
                    "source_column": "商品数量(件)",
                    "confidence": 1.0,
                    "confirmed": True,
                    "reasoning": "",
                },
                {
                    "logical_name": "商品规格",
                    "source_column": "商品规格",
                    "confidence": 1.0,
                    "confirmed": True,
                    "reasoning": "",
                },
                {
                    "logical_name": "商家编码-商品维度",
                    "source_column": "商家编码-商品维度",
                    "confidence": 1.0,
                    "confirmed": True,
                    "reasoning": "",
                },
                {
                    "logical_name": "商家实收金额(元)",
                    "source_column": "商家实收金额(元)",
                    "confidence": 1.0,
                    "confirmed": True,
                    "reasoning": "",
                },
            ],
            filters=[
                {
                    "field": "订单状态",
                    "operator": "equals",
                    "value": "已收货",
                }
            ],
            group_by=["商家编码-商品维度"],
            derived_fields=[
                {
                    "name": "双数",
                    "operation": "multiply",
                    "operands": [
                        {
                            "type": "extract_number",
                            "field": "商品规格",
                            "value": None,
                            "parser_profile": "spec_quantity",
                            "target_unit": "双",
                        },
                        {
                            "type": "field",
                            "field": "商品数量(件)",
                            "value": None,
                        },
                    ],
                }
            ],
            aggregations=[
                {
                    "name": "订单量",
                    "field": "商品数量(件)",
                    "operation": "count",
                },
                {
                    "name": "双数",
                    "field": "双数",
                    "operation": "sum",
                },
                {
                    "name": "实收金额",
                    "field": "商家实收金额(元)",
                    "operation": "sum",
                },
            ],
            requires_confirmation=False,
        )
    ]
