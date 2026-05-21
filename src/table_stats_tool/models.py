from __future__ import annotations

from typing import Any, Literal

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
    parser_profile: str | None = None
    target_unit: str | None = None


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


class ExtractColumnConfig(BaseModel):
    field_key: str
    field_kind: Literal["source_column", "logical_field", "derived_field"]
    display_name: str
    enabled: bool = True
    order: int = 0


class ExtractColumnState(ExtractColumnConfig):
    source_status: Literal["available", "missing", "new_untemplated"] = "available"


class RuleExecutionOptions(BaseModel):
    export_mode: Literal["summary_only", "extract_only", "summary_with_extract"] = "summary_only"
    extract_row_scope: Literal["matched_only", "all_rows"] = "matched_only"
    extra_extract_fields: list[str] = Field(default_factory=list)
    extract_template_id: str | None = None
    extract_column_configs: list[ExtractColumnConfig] = Field(default_factory=list)


class RuleExecutionRequest(ConfirmedRule, RuleExecutionOptions):
    pass


class ValidationStats(BaseModel):
    total_rows: int = 0
    matched_rows: int = 0
    filtered_out_rows: int = 0
    group_count: int = 0
    extract_number_attempts: int = 0
    extract_number_failures: int = 0


class SpecParseSuggestion(BaseModel):
    resolved_value: int | float | None = None
    confidence: Literal["high", "medium", "low", "none"] = "none"
    reasoning: str | None = None


class SpecParseIssue(BaseModel):
    raw_text: str
    normalized_text: str
    target_unit: str
    resolved_value: int | float | None = None
    confidence: Literal["high", "medium", "low", "none"] = "none"
    method: str
    occurrence_count: int = 0
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)
    ai_suggestion: SpecParseSuggestion | None = None
    ai_status: Literal["not_attempted", "skipped_unconfigured", "suggested", "no_suggestion", "failed", "timed_out"] = "not_attempted"
    ai_message: str | None = None
    requires_confirmation: bool = True


class RuleValidationResponse(BaseModel):
    blocking_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    derived_field_samples: list[dict[str, Any]] = Field(default_factory=list)
    summary_preview: list[dict[str, Any]] = Field(default_factory=list)
    extract_preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    extract_field_names: list[str] = Field(default_factory=list)
    extract_columns: list[ExtractColumnState] = Field(default_factory=list)
    extract_total_rows: int = 0
    extract_template_id: str | None = None
    extract_template_name: str | None = None
    extract_template_messages: list[str] = Field(default_factory=list)
    spec_parse_issues: list[SpecParseIssue] = Field(default_factory=list)
    stats: ValidationStats = Field(default_factory=ValidationStats)
    cache_hit: bool = False
    preview_total_count: int = 0
    summary_total_count: int = 0
    derived_sample_total_count: int = 0
    timings_ms: dict[str, int] = Field(default_factory=dict)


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
    total_rows: int = 0
    timings_ms: dict[str, int] = Field(default_factory=dict)


class StoredDataset(BaseModel):
    dataset_id: str
    filename: str
    columns: list[str]
    rows: list[dict[str, Any]]
    preview_rows: list[dict[str, Any]]
    sheet_name: str | None = None
    total_rows: int = 0
    timings_ms: dict[str, int] = Field(default_factory=dict)


class TemplateCreate(RuleDraftResponse):
    name: str


class TemplateRecord(TemplateCreate):
    id: str


class TemplateRenameRequest(BaseModel):
    name: str


class ExtractTemplateCreate(BaseModel):
    name: str
    columns: list[ExtractColumnConfig] = Field(default_factory=list)
    remember_last_used: bool = True


class ExtractTemplateRecord(ExtractTemplateCreate):
    id: str


class ExtractTemplateLastUsedState(BaseModel):
    template_id: str | None = None


class SpecMemoryEntry(BaseModel):
    raw_text: str
    normalized_text: str
    target_unit: str
    resolved_value: int | float
    source: str = "user_confirmed"


class SpecMemoryConfirmRequest(BaseModel):
    dataset_id: str | None = None
    entries: list[SpecMemoryEntry] = Field(default_factory=list)


class SpecRulePackRule(BaseModel):
    id: str
    name: str
    target_unit: str
    match_type: Literal["regex_extract", "regex_sum", "keyword_strategy"]
    pattern: str
    extract_strategy: Literal["take_first_unit_number", "sum_all_unit_numbers", "sum_color_prefixed_numbers"]
    confidence: Literal["high", "medium", "low"] = "medium"
    priority: int = 100
    enabled: bool = True
    examples: list[str] = Field(default_factory=list)


class SpecRulePack(BaseModel):
    rules: list[SpecRulePackRule] = Field(default_factory=list)


class SpecTrainingSample(BaseModel):
    raw_text: str
    normalized_text: str
    target_unit: str
    resolved_value: int | float
    source: str = "user_confirmed"
    dataset_context: dict[str, Any] = Field(default_factory=dict)


class SpecRuleEvaluationSample(BaseModel):
    raw_text: str
    target_unit: str
    expected_value: int | float
    note: str | None = None


class SpecRuleEvaluationRuleStat(BaseModel):
    rule_id: str
    rule_name: str
    matched_samples: int = 0
    correct_samples: int = 0


class SpecRuleEvaluationConflict(BaseModel):
    raw_text: str
    target_unit: str
    expected_value: int | float
    matching_rule_ids: list[str] = Field(default_factory=list)


class SpecRuleEvaluationMiss(BaseModel):
    raw_text: str
    target_unit: str
    expected_value: int | float
    note: str | None = None


class SpecRuleEvaluationReport(BaseModel):
    total_samples: int = 0
    matched_samples: int = 0
    correct_samples: int = 0
    match_rate: float = 0.0
    accuracy_rate: float = 0.0
    rule_stats: list[SpecRuleEvaluationRuleStat] = Field(default_factory=list)
    conflict_samples: list[SpecRuleEvaluationConflict] = Field(default_factory=list)
    uncovered_samples: list[SpecRuleEvaluationMiss] = Field(default_factory=list)
