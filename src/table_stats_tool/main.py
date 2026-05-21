from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
from importlib import resources
import json
from pathlib import Path
import time

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from table_stats_tool.ai import AIGenerationError, OpenAICompatibleAiService
from table_stats_tool.aggregation import RuleEvaluation, evaluate_rule
from table_stats_tool.file_formats import export_result_workbook, read_spreadsheet_bytes
from table_stats_tool.models import (
    AiSettings,
    ExtractTemplateCreate,
    ExtractTemplateLastUsedState,
    GenerateRuleRequest,
    RuleExecutionRequest,
    SpecMemoryConfirmRequest,
    SpecParseIssue,
    SpecParseSuggestion,
    TemplateCreate,
    TemplateRenameRequest,
)
from table_stats_tool.runtime import resolve_runtime_config
from table_stats_tool.storage import LocalStorage

APP_TITLE = "Table Stats Tool"
NO_STORE_HEADERS = {"Cache-Control": "no-store"}


def create_app(base_dir: Path | str, ai_service=None) -> FastAPI:
    storage = LocalStorage(Path(base_dir))
    app = FastAPI(title=APP_TITLE)
    resolved_ai_service = ai_service or OpenAICompatibleAiService(storage)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return HTMLResponse(content=_read_static_file("index.html"), headers=NO_STORE_HEADERS)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/static/{filename}")
    def static_file(filename: str) -> Response:
        media_type = "text/plain"
        if filename.endswith(".css"):
            media_type = "text/css; charset=utf-8"
        if filename.endswith(".js"):
            media_type = "application/javascript; charset=utf-8"
        return Response(content=_read_static_file(filename), media_type=media_type, headers=NO_STORE_HEADERS)

    @app.post("/api/files/upload")
    async def upload_file(file: UploadFile = File(...)):
        payload = await file.read()
        started_at = time.perf_counter()
        try:
            columns, rows, sheet_name = read_spreadsheet_bytes(file.filename or "upload.csv", payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        parse_ms = int((time.perf_counter() - started_at) * 1000)
        dataset = storage.save_dataset(
            file.filename or "upload.csv",
            columns,
            rows,
            sheet_name,
            timings_ms={"parse": parse_ms},
        )
        return dataset.model_dump()

    @app.put("/api/settings/ai")
    def save_ai_settings(settings: AiSettings):
        return storage.save_ai_settings(settings).model_dump()

    @app.get("/api/settings/ai")
    def get_ai_settings():
        return storage.get_ai_settings().model_dump()

    @app.post("/api/rules/generate")
    def generate_rule(request: GenerateRuleRequest):
        try:
            dataset = storage.get_dataset(request.dataset_id)
            draft = resolved_ai_service.generate_rule(
                request.natural_language_request,
                dataset.columns,
                dataset.preview_rows,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Dataset not found") from exc
        except AIGenerationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except httpx.TimeoutException as exc:
            raise HTTPException(status_code=504, detail="AI 规则生成超时") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        draft.dataset_id = request.dataset_id
        draft.requires_confirmation = draft.requires_confirmation or any(
            (not mapping.confirmed) or not mapping.source_column
            for mapping in draft.field_mappings
        )
        return draft.model_dump()

    @app.post("/api/rules/validate")
    def validate(draft: RuleExecutionRequest):
        if not draft.dataset_id:
            raise HTTPException(status_code=400, detail="Missing dataset_id")

        try:
            dataset = storage.get_dataset(draft.dataset_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Dataset not found") from exc

        evaluation, cache_hit, elapsed_ms = _resolve_rule_evaluation(storage, dataset.rows, draft)
        report = _attach_spec_parse_suggestions(storage, resolved_ai_service, evaluation.validation_report)
        report = report.model_copy(
            update={
                "cache_hit": cache_hit,
                "timings_ms": {"evaluate": elapsed_ms},
                "extract_template_name": _resolve_extract_template_name(storage, draft.extract_template_id),
            }
        )
        return report.model_dump()

    @app.post("/api/rules/execute")
    def execute(draft: RuleExecutionRequest):
        if not draft.dataset_id:
            raise HTTPException(status_code=400, detail="Missing dataset_id")

        try:
            dataset = storage.get_dataset(draft.dataset_id)
            evaluation, cache_hit, elapsed_ms = _resolve_rule_evaluation(storage, dataset.rows, draft)
            if evaluation.validation_report.blocking_errors:
                raise HTTPException(status_code=400, detail="; ".join(evaluation.validation_report.blocking_errors))
            result = evaluation.aggregation_result
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Dataset not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        workbook_bytes = export_result_workbook(result, export_mode=draft.export_mode)
        headers = {
            "Content-Disposition": 'attachment; filename="result.xlsx"',
            "X-Table-Stats-Cache": "hit" if cache_hit else "miss",
            "X-Table-Stats-Evaluate-Ms": str(elapsed_ms),
        }
        return Response(
            content=workbook_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers=headers,
        )

    @app.post("/api/templates")
    def create_template(payload: TemplateCreate):
        return storage.save_template(payload).model_dump()

    @app.get("/api/templates")
    def list_templates():
        return [template.model_dump() for template in storage.list_templates()]

    @app.get("/api/templates/{template_id}")
    def get_template(template_id: str):
        try:
            return storage.get_template(template_id).model_dump()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Template not found") from exc

    @app.patch("/api/templates/{template_id}")
    def rename_template(template_id: str, payload: TemplateRenameRequest):
        try:
            return storage.rename_template(template_id, payload.name).model_dump()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Template not found") from exc

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: str):
        try:
            storage.delete_template(template_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Template not found") from exc
        return {"status": "deleted", "id": template_id}

    @app.post("/api/extract-templates")
    def create_extract_template(payload: ExtractTemplateCreate):
        return storage.save_extract_template(payload).model_dump()

    @app.get("/api/extract-templates")
    def list_extract_templates():
        return [template.model_dump() for template in storage.list_extract_templates()]

    @app.get("/api/extract-templates/last-used")
    def get_last_used_extract_template():
        return ExtractTemplateLastUsedState(template_id=storage.get_last_used_extract_template_id()).model_dump()

    @app.put("/api/extract-templates/last-used")
    def set_last_used_extract_template(payload: ExtractTemplateLastUsedState):
        return storage.set_last_used_extract_template_id(payload.template_id).model_dump()

    @app.get("/api/extract-templates/{template_id}")
    def get_extract_template(template_id: str):
        try:
            return storage.get_extract_template(template_id).model_dump()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Extract template not found") from exc

    @app.patch("/api/extract-templates/{template_id}")
    def rename_extract_template(template_id: str, payload: TemplateRenameRequest):
        try:
            return storage.rename_extract_template(template_id, payload.name).model_dump()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Extract template not found") from exc

    @app.delete("/api/extract-templates/{template_id}")
    def delete_extract_template(template_id: str):
        try:
            storage.delete_extract_template(template_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Extract template not found") from exc
        return {"status": "deleted", "id": template_id}

    @app.post("/api/spec-memory/confirm")
    def confirm_spec_memory(payload: SpecMemoryConfirmRequest):
        dataset_context: dict[str, object] = {}
        if payload.dataset_id:
            try:
                dataset = storage.get_dataset(payload.dataset_id)
                dataset_context = {
                    "dataset_id": dataset.dataset_id,
                    "filename": dataset.filename,
                    "sheet_name": dataset.sheet_name,
                    "columns": dataset.columns,
                }
            except FileNotFoundError:
                dataset_context = {"dataset_id": payload.dataset_id}
        confirmed = storage.confirm_spec_memory_entries_with_context(payload.entries, dataset_context=dataset_context)
        return {"entries": [entry.model_dump() for entry in confirmed]}

    return app


def _read_static_file(filename: str) -> str:
    return resources.files("table_stats_tool.static").joinpath(filename).read_text(encoding="utf-8")


def _resolve_rule_evaluation(storage: LocalStorage, rows: list[dict], draft: RuleExecutionRequest) -> tuple[RuleEvaluation, bool, int]:
    cache_key = _build_rule_cache_key(draft)
    cached = storage.get_cached_rule_evaluation(draft.dataset_id or "", cache_key)
    if cached is not None:
        return cached, True, 0

    started_at = time.perf_counter()
    evaluation = evaluate_rule(
        rows,
        draft,
        spec_memory=storage.get_spec_memory_lookup(),
        spec_rule_pack=storage.get_spec_rule_pack(),
    )
    elapsed_ms = int((time.perf_counter() - started_at) * 1000)
    storage.save_cached_rule_evaluation(draft.dataset_id or "", cache_key, evaluation)
    return evaluation, False, elapsed_ms


def _resolve_extract_template_name(storage: LocalStorage, template_id: str | None) -> str | None:
    if not template_id:
        return None
    try:
        return storage.get_extract_template(template_id).name
    except FileNotFoundError:
        return None


def _attach_spec_parse_suggestions(storage: LocalStorage, ai_service, report):
    if not report.spec_parse_issues:
        return report

    enriched_issues: list[SpecParseIssue | None] = [None] * len(report.spec_parse_issues)
    has_ai_method = hasattr(ai_service, "suggest_spec_quantity")
    settings = storage.get_ai_settings()
    has_ai_settings = bool(settings.base_url and settings.api_key and settings.model)
    ai_candidates: list[tuple[int, SpecParseIssue]] = []

    for index, issue in enumerate(report.spec_parse_issues):
        if issue.confidence not in {"low", "none"}:
            enriched_issues[index] = issue.model_copy(update={"ai_status": "not_attempted", "ai_message": None})
            continue
        if not has_ai_method:
            enriched_issues[index] = issue.model_copy(update={"ai_status": "not_attempted", "ai_message": None})
            continue
        if not has_ai_settings:
            enriched_issues[index] = issue.model_copy(
                update={
                    "ai_status": "skipped_unconfigured",
                    "ai_message": "AI settings are not configured yet.",
                    "ai_suggestion": None,
                }
            )
            continue
        ai_candidates.append((index, issue))

    if ai_candidates:
        max_workers = min(4, len(ai_candidates))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_map = {
                executor.submit(_suggest_single_issue, ai_service, issue): (index, issue)
                for index, issue in ai_candidates
            }
            for future in as_completed(future_map):
                index, original_issue = future_map[future]
                try:
                    enriched_issues[index] = future.result()
                except Exception as exc:  # pragma: no cover
                    enriched_issues[index] = original_issue.model_copy(
                        update={"ai_status": "failed", "ai_message": str(exc), "ai_suggestion": None}
                    )

    return report.model_copy(update={"spec_parse_issues": [issue for issue in enriched_issues if issue is not None]})


def _suggest_single_issue(ai_service, issue: SpecParseIssue) -> SpecParseIssue:
    try:
        suggestion = ai_service.suggest_spec_quantity(issue.raw_text, issue.normalized_text, issue.target_unit)
    except AIGenerationError as exc:
        status = "timed_out" if exc.status_code == 504 else "failed"
        return issue.model_copy(update={"ai_status": status, "ai_message": exc.message, "ai_suggestion": None})
    except (ValueError, httpx.HTTPError) as exc:
        return issue.model_copy(update={"ai_status": "failed", "ai_message": str(exc), "ai_suggestion": None})

    if suggestion is None:
        return issue.model_copy(
            update={
                "ai_status": "no_suggestion",
                "ai_message": "AI did not return a usable numeric suggestion.",
                "ai_suggestion": None,
            }
        )

    normalized_suggestion = suggestion if isinstance(suggestion, SpecParseSuggestion) else SpecParseSuggestion.model_validate(suggestion)
    if normalized_suggestion.resolved_value is None or normalized_suggestion.confidence == "none":
        return issue.model_copy(
            update={
                "ai_status": "no_suggestion",
                "ai_message": normalized_suggestion.reasoning or "AI did not return a usable numeric suggestion.",
                "ai_suggestion": None,
            }
        )

    return issue.model_copy(
        update={
            "ai_suggestion": normalized_suggestion,
            "ai_status": "suggested",
            "ai_message": None,
        }
    )


def _build_rule_cache_key(draft: RuleExecutionRequest) -> str:
    payload = draft.model_dump(exclude={"dataset_id", "natural_language_request", "requires_confirmation"})
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(serialized.encode("utf-8")).hexdigest()


app = create_app(resolve_runtime_config().data_dir)
