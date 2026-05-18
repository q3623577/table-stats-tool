from __future__ import annotations

from importlib import resources
from pathlib import Path

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response

from table_stats_tool.ai import AIGenerationError, OpenAICompatibleAiService
from table_stats_tool.aggregation import execute_rule, validate_rule
from table_stats_tool.file_formats import export_result_workbook, read_spreadsheet_bytes
from table_stats_tool.models import (
    AiSettings,
    ConfirmedRule,
    GenerateRuleRequest,
    TemplateCreate,
    TemplateRenameRequest,
)
from table_stats_tool.runtime import resolve_runtime_config
from table_stats_tool.storage import LocalStorage

APP_TITLE = "表格统计工具"


def create_app(base_dir: Path | str, ai_service=None) -> FastAPI:
    storage = LocalStorage(Path(base_dir))
    app = FastAPI(title=APP_TITLE)
    resolved_ai_service = ai_service or OpenAICompatibleAiService(storage)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return _read_static_file("index.html")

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
        return Response(content=_read_static_file(filename), media_type=media_type)

    @app.post("/api/files/upload")
    async def upload_file(file: UploadFile = File(...)):
        payload = await file.read()
        try:
            columns, rows, sheet_name = read_spreadsheet_bytes(file.filename or "upload.csv", payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        dataset = storage.save_dataset(file.filename or "upload.csv", columns, rows, sheet_name)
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
            raise HTTPException(status_code=404, detail="找不到上传数据") from exc
        except AIGenerationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except httpx.TimeoutException as exc:
            raise HTTPException(
                status_code=504,
                detail="AI 生成规则超时了。当前模型响应较慢，请稍后重试，或换用更快的模型。",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        draft.dataset_id = request.dataset_id
        draft.requires_confirmation = draft.requires_confirmation or any(
            (not mapping.confirmed) or not mapping.source_column for mapping in draft.field_mappings
        )
        return draft.model_dump()

    @app.post("/api/rules/validate")
    def validate(draft: ConfirmedRule):
        if not draft.dataset_id:
            raise HTTPException(status_code=400, detail="缺少 dataset_id")

        try:
            dataset = storage.get_dataset(draft.dataset_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到上传数据") from exc

        report = validate_rule(dataset.rows, draft)
        return report.model_dump()

    @app.post("/api/rules/execute")
    def execute(draft: ConfirmedRule):
        if not draft.dataset_id:
            raise HTTPException(status_code=400, detail="缺少 dataset_id")

        try:
            dataset = storage.get_dataset(draft.dataset_id)
            validation_report = validate_rule(dataset.rows, draft)
            if validation_report.blocking_errors:
                raise HTTPException(status_code=400, detail="；".join(validation_report.blocking_errors))
            result = execute_rule(dataset.rows, draft)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到上传数据") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        workbook_bytes = export_result_workbook(result)
        headers = {"Content-Disposition": 'attachment; filename="result.xlsx"'}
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
            raise HTTPException(status_code=404, detail="找不到模板") from exc

    @app.patch("/api/templates/{template_id}")
    def rename_template(template_id: str, payload: TemplateRenameRequest):
        try:
            return storage.rename_template(template_id, payload.name).model_dump()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到模板") from exc

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: str):
        try:
            storage.delete_template(template_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到模板") from exc
        return {"status": "deleted", "id": template_id}

    return app


def _read_static_file(filename: str) -> str:
    return resources.files("table_stats_tool.static").joinpath(filename).read_text(encoding="utf-8")


app = create_app(resolve_runtime_config().data_dir)
