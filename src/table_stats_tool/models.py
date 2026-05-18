from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class FieldMapping(BaseModel):
    logical_name: str
    source_column: str | None = None
    confidence: float = 0.0
    confirmed: bool = False
    reasoning: str | None = None


class FilterCondition(BaseModel):
    field: str
    operator: str
    value: Any = None


class OperandSpec(BaseModel):
    type: str
    field: str | None = None
    value: Any = None


class DerivedField(BaseModel):
    name: str
    operation: str
    operands: list[OperandSpec] = Field(default_factory=list)


class AggregationMetric(BaseModel):
    name: str
    field: str
    operation: str


class RuleDraftResponse(BaseModel):
    dataset_id: str | None = None
    natural_language_request: str
    field_mappings: list[FieldMapping] = Field(default_factory=list)
    filters: list[FilterCondition] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    derived_fields: list[DerivedField] = Field(default_factory=list)
    aggregations: list[AggregationMetric] = Field(default_factory=list)
    requires_confirmation: bool = True


class ConfirmedRule(RuleDraftResponse):
    pass


class ValidationStats(BaseModel):
    total_rows: int = 0
    matched_rows: int = 0
    filtered_out_rows: int = 0
    group_count: int = 0
    extract_number_attempts: int = 0
    extract_number_failures: int = 0


class RuleValidationResponse(BaseModel):
    blocking_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    derived_field_samples: list[dict[str, Any]] = Field(default_factory=list)
    summary_preview: list[dict[str, Any]] = Field(default_factory=list)
    stats: ValidationStats = Field(default_factory=ValidationStats)


class AiSettings(BaseModel):
    base_url: str = ""
    api_key: str = ""
    model: str = ""


class GenerateRuleRequest(BaseModel):
    dataset_id: str
    natural_language_request: str


class DatasetPreview(BaseModel):
    dataset_id: str
    filename: str
    columns: list[str]
    preview_rows: list[dict[str, Any]]
    sheet_name: str | None = None


class StoredDataset(BaseModel):
    dataset_id: str
    filename: str
    columns: list[str]
    rows: list[dict[str, Any]]
    preview_rows: list[dict[str, Any]]
    sheet_name: str | None = None


class TemplateCreate(RuleDraftResponse):
    name: str


class TemplateRecord(TemplateCreate):
    id: str


class TemplateRenameRequest(BaseModel):
    name: str
