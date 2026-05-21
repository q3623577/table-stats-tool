from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import time
from uuid import uuid4

from table_stats_tool.aggregation import RuleEvaluation
from table_stats_tool.default_templates import build_default_templates
from table_stats_tool.models import (
    AiSettings,
    DatasetPreview,
    ExtractTemplateCreate,
    ExtractTemplateLastUsedState,
    ExtractTemplateRecord,
    SpecMemoryEntry,
    SpecRulePack,
    SpecTrainingSample,
    StoredDataset,
    TemplateCreate,
    TemplateRecord,
)
from table_stats_tool.spec_parsing import build_spec_memory_key


@dataclass
class CachedRuleEvaluation:
    created_at: float
    evaluation: RuleEvaluation


class LocalStorage:
    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.datasets_dir = self.base_dir / "datasets"
        self.templates_dir = self.base_dir / "templates"
        self.extract_templates_dir = self.base_dir / "extract_templates"
        self.settings_path = self.base_dir / "ai_settings.json"
        self.extract_template_settings_path = self.base_dir / "extract_template_settings.json"
        self.spec_memory_path = self.base_dir / "spec_memory.json"
        self.spec_rule_pack_path = self.base_dir / "spec_rule_pack.json"
        self.spec_training_samples_path = self.base_dir / "spec_training_samples.json"
        self.template_seed_marker = self.base_dir / ".default_templates_seeded"
        self.rule_cache_ttl_seconds = 300
        self._dataset_cache: dict[str, StoredDataset] = {}
        self._rule_cache: dict[tuple[str, str], CachedRuleEvaluation] = {}

        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self.extract_templates_dir.mkdir(parents=True, exist_ok=True)

        self._seed_default_templates_once()

    def save_dataset(
        self,
        filename: str,
        columns: list[str],
        rows: list[dict],
        sheet_name: str | None,
        timings_ms: dict[str, int] | None = None,
    ) -> DatasetPreview:
        dataset_id = uuid4().hex
        preview_rows = rows[:5]
        dataset = StoredDataset(
            dataset_id=dataset_id,
            filename=filename,
            columns=columns,
            rows=rows,
            preview_rows=preview_rows,
            sheet_name=sheet_name,
            total_rows=len(rows),
            timings_ms=timings_ms or {},
        )
        self._dataset_cache[dataset_id] = dataset
        self._write_json(self.datasets_dir / f"{dataset_id}.json", dataset.model_dump())
        return DatasetPreview(
            dataset_id=dataset_id,
            filename=filename,
            columns=columns,
            preview_rows=preview_rows,
            sheet_name=sheet_name,
            total_rows=len(rows),
            timings_ms=timings_ms or {},
        )

    def get_dataset(self, dataset_id: str) -> StoredDataset:
        cached = self._dataset_cache.get(dataset_id)
        if cached is not None:
            return cached
        payload = self._read_json(self.datasets_dir / f"{dataset_id}.json")
        dataset = StoredDataset.model_validate(payload)
        self._dataset_cache[dataset_id] = dataset
        return dataset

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
        record = self._upgrade_template_record(record)
        self._write_json(self.templates_dir / f"{template_id}.json", record.model_dump())
        return record

    def list_templates(self) -> list[TemplateRecord]:
        records = []
        for path in sorted(self.templates_dir.glob("*.json")):
            record = TemplateRecord.model_validate(self._read_json(path))
            upgraded = self._upgrade_template_record(record)
            if upgraded != record:
                self._write_json(path, upgraded.model_dump())
            records.append(upgraded)
        return sorted(records, key=lambda item: item.name)

    def get_template(self, template_id: str) -> TemplateRecord:
        path = self.templates_dir / f"{template_id}.json"
        record = TemplateRecord.model_validate(self._read_json(path))
        upgraded = self._upgrade_template_record(record)
        if upgraded != record:
            self._write_json(path, upgraded.model_dump())
        return upgraded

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

    def save_extract_template(self, payload: ExtractTemplateCreate) -> ExtractTemplateRecord:
        template_id = uuid4().hex
        record = ExtractTemplateRecord(id=template_id, **payload.model_dump())
        self._write_json(self.extract_templates_dir / f"{template_id}.json", record.model_dump())
        return record

    def list_extract_templates(self) -> list[ExtractTemplateRecord]:
        records = []
        for path in sorted(self.extract_templates_dir.glob("*.json")):
            records.append(ExtractTemplateRecord.model_validate(self._read_json(path)))
        return sorted(records, key=lambda item: item.name)

    def get_extract_template(self, template_id: str) -> ExtractTemplateRecord:
        path = self.extract_templates_dir / f"{template_id}.json"
        return ExtractTemplateRecord.model_validate(self._read_json(path))

    def rename_extract_template(self, template_id: str, name: str) -> ExtractTemplateRecord:
        record = self.get_extract_template(template_id)
        updated = record.model_copy(update={"name": name})
        self._write_json(self.extract_templates_dir / f"{template_id}.json", updated.model_dump())
        return updated

    def delete_extract_template(self, template_id: str) -> None:
        path = self.extract_templates_dir / f"{template_id}.json"
        if not path.exists():
            raise FileNotFoundError(path)
        path.unlink()
        if self.get_last_used_extract_template_id() == template_id:
            self.set_last_used_extract_template_id(None)

    def get_last_used_extract_template_id(self) -> str | None:
        if not self.extract_template_settings_path.exists():
            return None
        payload = ExtractTemplateLastUsedState.model_validate(self._read_json(self.extract_template_settings_path))
        return payload.template_id

    def set_last_used_extract_template_id(self, template_id: str | None) -> ExtractTemplateLastUsedState:
        state = ExtractTemplateLastUsedState(template_id=template_id)
        self._write_json(self.extract_template_settings_path, state.model_dump())
        return state

    def get_cached_rule_evaluation(self, dataset_id: str, rule_key: str) -> RuleEvaluation | None:
        cache_entry = self._rule_cache.get((dataset_id, rule_key))
        if cache_entry is None:
            return None
        if time.monotonic() - cache_entry.created_at > self.rule_cache_ttl_seconds:
            self._rule_cache.pop((dataset_id, rule_key), None)
            return None
        return cache_entry.evaluation

    def save_cached_rule_evaluation(self, dataset_id: str, rule_key: str, evaluation: RuleEvaluation) -> None:
        self._rule_cache[(dataset_id, rule_key)] = CachedRuleEvaluation(
            created_at=time.monotonic(),
            evaluation=evaluation,
        )

    def list_spec_memory_entries(self) -> list[SpecMemoryEntry]:
        if not self.spec_memory_path.exists():
            return []
        payload = self._read_json(self.spec_memory_path)
        return [SpecMemoryEntry.model_validate(item) for item in payload.get("entries", [])]

    def get_spec_memory_lookup(self) -> dict[str, SpecMemoryEntry]:
        return {
            build_spec_memory_key(entry.normalized_text, entry.target_unit): entry
            for entry in self.list_spec_memory_entries()
        }

    def confirm_spec_memory_entries(self, entries: list[SpecMemoryEntry]) -> list[SpecMemoryEntry]:
        return self.confirm_spec_memory_entries_with_context(entries)

    def confirm_spec_memory_entries_with_context(
        self,
        entries: list[SpecMemoryEntry],
        dataset_context: dict | None = None,
    ) -> list[SpecMemoryEntry]:
        existing = self.get_spec_memory_lookup()
        for entry in entries:
            existing[build_spec_memory_key(entry.normalized_text, entry.target_unit)] = entry

        ordered_entries = sorted(existing.values(), key=lambda item: (item.target_unit, item.normalized_text))
        self._write_json(self.spec_memory_path, {"entries": [entry.model_dump() for entry in ordered_entries]})
        self.append_spec_training_samples(
            [
                SpecTrainingSample(
                    raw_text=entry.raw_text,
                    normalized_text=entry.normalized_text,
                    target_unit=entry.target_unit,
                    resolved_value=entry.resolved_value,
                    source=entry.source,
                    dataset_context=dataset_context or {},
                )
                for entry in entries
            ]
        )
        self.clear_rule_cache()
        return ordered_entries

    def get_spec_rule_pack(self) -> SpecRulePack:
        if not self.spec_rule_pack_path.exists():
            return SpecRulePack()
        return SpecRulePack.model_validate(self._read_json(self.spec_rule_pack_path))

    def save_spec_rule_pack(self, pack: SpecRulePack) -> SpecRulePack:
        self._write_json(self.spec_rule_pack_path, pack.model_dump())
        self.clear_rule_cache()
        return pack

    def list_spec_training_samples(self) -> list[SpecTrainingSample]:
        if not self.spec_training_samples_path.exists():
            return []
        payload = self._read_json(self.spec_training_samples_path)
        return [SpecTrainingSample.model_validate(item) for item in payload.get("samples", [])]

    def append_spec_training_samples(self, samples: list[SpecTrainingSample]) -> list[SpecTrainingSample]:
        existing = self.list_spec_training_samples()
        existing.extend(samples)
        self._write_json(self.spec_training_samples_path, {"samples": [sample.model_dump() for sample in existing]})
        return existing

    def clear_rule_cache(self) -> None:
        self._rule_cache.clear()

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

    def _upgrade_template_record(self, record: TemplateRecord) -> TemplateRecord:
        derived_fields = []
        changed = False
        for derived_field in record.derived_fields:
            operands = []
            for operand in derived_field.operands:
                updates: dict[str, str] = {}
                if self._should_apply_pair_parser_default(derived_field.name, operand.type, operand.field):
                    if not operand.parser_profile:
                        updates["parser_profile"] = "spec_quantity"
                    if not operand.target_unit:
                        updates["target_unit"] = "双"
                if updates:
                    changed = True
                    operands.append(operand.model_copy(update=updates))
                else:
                    operands.append(operand)
            derived_fields.append(derived_field.model_copy(update={"operands": operands}))

        if not changed:
            return record
        return record.model_copy(update={"derived_fields": derived_fields})

    @staticmethod
    def _should_apply_pair_parser_default(derived_field_name: str, operand_type: str, operand_field: str | None) -> bool:
        if operand_type != "extract_number":
            return False
        if derived_field_name not in {"双数", "销售双数"}:
            return False
        return bool(operand_field and "规格" in operand_field)
