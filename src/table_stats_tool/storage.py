from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from table_stats_tool.default_templates import build_default_templates
from table_stats_tool.models import AiSettings, DatasetPreview, StoredDataset, TemplateCreate, TemplateRecord


class LocalStorage:
    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.datasets_dir = self.base_dir / "datasets"
        self.templates_dir = self.base_dir / "templates"
        self.settings_path = self.base_dir / "ai_settings.json"
        self.template_seed_marker = self.base_dir / ".default_templates_seeded"

        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        self.templates_dir.mkdir(parents=True, exist_ok=True)

        self._seed_default_templates_once()

    def save_dataset(self, filename: str, columns: list[str], rows: list[dict], sheet_name: str | None) -> DatasetPreview:
        dataset_id = uuid4().hex
        preview_rows = rows[:5]
        dataset = StoredDataset(
            dataset_id=dataset_id,
            filename=filename,
            columns=columns,
            rows=rows,
            preview_rows=preview_rows,
            sheet_name=sheet_name,
        )
        self._write_json(self.datasets_dir / f"{dataset_id}.json", dataset.model_dump())
        return DatasetPreview(
            dataset_id=dataset_id,
            filename=filename,
            columns=columns,
            preview_rows=preview_rows,
            sheet_name=sheet_name,
        )

    def get_dataset(self, dataset_id: str) -> StoredDataset:
        payload = self._read_json(self.datasets_dir / f"{dataset_id}.json")
        return StoredDataset.model_validate(payload)

    def save_ai_settings(self, settings: AiSettings) -> AiSettings:
        self._write_json(self.settings_path, settings.model_dump())
        return settings

    def get_ai_settings(self) -> AiSettings:
        if not self.settings_path.exists():
            return AiSettings()
        return AiSettings.model_validate(self._read_json(self.settings_path))

    def save_template(self, payload: TemplateCreate) -> TemplateRecord:
        template_id = uuid4().hex
        record = TemplateRecord(id=template_id, **payload.model_dump())
        self._write_json(self.templates_dir / f"{template_id}.json", record.model_dump())
        return record

    def list_templates(self) -> list[TemplateRecord]:
        records = [
            TemplateRecord.model_validate(self._read_json(path))
            for path in sorted(self.templates_dir.glob("*.json"))
        ]
        return sorted(records, key=lambda item: item.name)

    def get_template(self, template_id: str) -> TemplateRecord:
        return TemplateRecord.model_validate(self._read_json(self.templates_dir / f"{template_id}.json"))

    def rename_template(self, template_id: str, name: str) -> TemplateRecord:
        record = self.get_template(template_id)
        updated = record.model_copy(update={"name": name})
        self._write_json(self.templates_dir / f"{template_id}.json", updated.model_dump())
        return updated

    def delete_template(self, template_id: str) -> None:
        path = self.templates_dir / f"{template_id}.json"
        if not path.exists():
            raise FileNotFoundError(path)
        path.unlink()

    def _seed_default_templates_once(self) -> None:
        if self.template_seed_marker.exists():
            return

        if any(self.templates_dir.glob("*.json")):
            self.template_seed_marker.write_text("existing-templates\n", encoding="utf-8")
            return

        for template in build_default_templates():
            self.save_template(template)

        self.template_seed_marker.write_text("seeded\n", encoding="utf-8")

    def _write_json(self, path: Path, payload: dict) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _read_json(self, path: Path) -> dict:
        if not path.exists():
            raise FileNotFoundError(path)
        return json.loads(path.read_text(encoding="utf-8"))
