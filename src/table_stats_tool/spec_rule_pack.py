from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import re
import unicodedata
import argparse

from table_stats_tool.models import (
    SpecRuleEvaluationConflict,
    SpecRuleEvaluationMiss,
    SpecRuleEvaluationReport,
    SpecRuleEvaluationRuleStat,
    SpecRuleEvaluationSample,
    SpecRulePack,
    SpecRulePackRule,
    SpecTrainingSample,
)

COLOR_WORDS = (
    "白色",
    "黑色",
    "奶白",
    "浅灰",
    "深灰",
    "灰色",
    "蓝色",
    "红色",
    "紫色",
    "绿色",
    "黄色",
    "棕色",
    "粉色",
    "橙色",
)


def get_applicable_rules(rule_pack: SpecRulePack | None, target_unit: str) -> list[SpecRulePackRule]:
    if rule_pack is None:
        return []
    return sorted(
        [
            rule
            for rule in rule_pack.rules
            if rule.enabled and rule.target_unit == target_unit
        ],
        key=lambda item: (item.priority, item.id),
    )


def apply_spec_rule_pack(normalized_text: str, target_unit: str, rule_pack: SpecRulePack | None) -> dict | None:
    matches = collect_matching_rules(normalized_text, target_unit, rule_pack)
    if not matches:
        return None

    match = matches[0]
    return {
        "rule_id": match["rule"].id,
        "rule_name": match["rule"].name,
        "value": match["value"],
        "method": "rule_pack_sum" if match["mode"] == "sum" else "rule_pack_single",
        "matched_fragments": match["fragments"],
    }


def collect_matching_rules(normalized_text: str, target_unit: str, rule_pack: SpecRulePack | None) -> list[dict]:
    results: list[dict] = []
    for rule in get_applicable_rules(rule_pack, target_unit):
        parsed = _apply_rule(rule, normalized_text)
        if parsed is None:
            continue
        parsed["rule"] = rule
        results.append(parsed)
    return results


def evaluate_spec_rule_pack_samples(
    rule_pack: SpecRulePack,
    samples: list[SpecRuleEvaluationSample],
) -> SpecRuleEvaluationReport:
    rule_stats_map: dict[str, SpecRuleEvaluationRuleStat] = {
        rule.id: SpecRuleEvaluationRuleStat(rule_id=rule.id, rule_name=rule.name)
        for rule in get_applicable_rules(rule_pack, target_unit="双") + [rule for rule in rule_pack.rules if rule.target_unit != "双"]
    }
    matched_samples = 0
    correct_samples = 0
    conflicts: list[SpecRuleEvaluationConflict] = []
    uncovered: list[SpecRuleEvaluationMiss] = []

    for sample in samples:
        normalized_text = normalize_rule_pack_text(sample.raw_text)
        matches = collect_matching_rules(normalized_text, sample.target_unit, rule_pack)
        if not matches:
            uncovered.append(
                SpecRuleEvaluationMiss(
                    raw_text=sample.raw_text,
                    target_unit=sample.target_unit,
                    expected_value=sample.expected_value,
                    note=sample.note,
                )
            )
            continue

        matched_samples += 1
        best = matches[0]
        stat = rule_stats_map.setdefault(
            best["rule"].id,
            SpecRuleEvaluationRuleStat(rule_id=best["rule"].id, rule_name=best["rule"].name),
        )
        stat.matched_samples += 1
        if float(best["value"]) == float(sample.expected_value):
            stat.correct_samples += 1
            correct_samples += 1

        if len(matches) > 1:
            conflicts.append(
                SpecRuleEvaluationConflict(
                    raw_text=sample.raw_text,
                    target_unit=sample.target_unit,
                    expected_value=sample.expected_value,
                    matching_rule_ids=[item["rule"].id for item in matches],
                )
            )

    total_samples = len(samples)
    match_rate = matched_samples / total_samples if total_samples else 0.0
    accuracy_rate = correct_samples / total_samples if total_samples else 0.0
    return SpecRuleEvaluationReport(
        total_samples=total_samples,
        matched_samples=matched_samples,
        correct_samples=correct_samples,
        match_rate=match_rate,
        accuracy_rate=accuracy_rate,
        rule_stats=sorted(rule_stats_map.values(), key=lambda item: item.rule_id),
        conflict_samples=conflicts,
        uncovered_samples=uncovered,
    )


def _apply_rule(rule: SpecRulePackRule, normalized_text: str) -> dict | None:
    if rule.match_type == "regex_extract":
        match = re.search(rule.pattern, normalized_text)
        if not match:
            return None
        value = _extract_match_value(match)
        if value is None:
            return None
        return {"value": value, "fragments": [match.group(0)], "mode": "single"}

    if rule.match_type == "regex_sum":
        matches = list(re.finditer(rule.pattern, normalized_text))
        if not matches:
            return None
        values = [_extract_match_value(match) for match in matches]
        parsed_values = [value for value in values if value is not None]
        if not parsed_values:
            return None
        return {"value": sum(parsed_values, Decimal("0")), "fragments": [match.group(0) for match in matches], "mode": "sum"}

    if rule.match_type == "keyword_strategy":
        if not re.search(rule.pattern, normalized_text):
            return None
        if rule.extract_strategy == "sum_color_prefixed_numbers":
            fragments = _find_color_prefixed_number_fragments(normalized_text)
            if not fragments:
                return None
            return {
                "value": sum((fragment["value"] for fragment in fragments), Decimal("0")),
                "fragments": [fragment["fragment"] for fragment in fragments],
                "mode": "sum",
            }
        if rule.extract_strategy == "take_first_unit_number":
            match = re.search(rule.pattern, normalized_text)
            if not match:
                return None
            value = _extract_match_value(match)
            if value is None:
                return None
            return {"value": value, "fragments": [match.group(0)], "mode": "single"}

    return None


def _extract_match_value(match: re.Match[str]) -> Decimal | None:
    token = match.groupdict().get("value")
    if token is None and match.groups():
        token = match.group(1)
    if token is None:
        return None
    if not re.fullmatch(r"\d+", token):
        return None
    return Decimal(token)


def _find_color_prefixed_number_fragments(text: str) -> list[dict]:
    fragments: list[dict] = []
    color_pattern = "|".join(sorted(COLOR_WORDS, key=len, reverse=True))
    for match in re.finditer(fr"(?P<value>\d+)(?P<color>{color_pattern})", text):
        value = _extract_match_value(match)
        if value is None:
            continue
        fragments.append({"fragment": match.group(0), "value": value})
    return fragments


def normalize_rule_pack_text(value: object) -> str:
    normalized = unicodedata.normalize("NFKC", "" if value is None else str(value))
    normalized = normalized.replace("×", "*").replace("x", "*").replace("X", "*")
    normalized = normalized.replace("／", "/")
    normalized = normalized.replace("、", "+").replace("，", "+").replace(",", "+")
    normalized = normalized.replace("；", "+").replace(";", "+")
    normalized = re.sub(r"\s+", "", normalized)
    return normalized


def load_rule_pack_file(path: str | Path) -> SpecRulePack:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return SpecRulePack.model_validate(payload)


def load_evaluation_samples_file(path: str | Path) -> list[SpecRuleEvaluationSample]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    items = payload.get("samples", payload)
    return [SpecRuleEvaluationSample.model_validate(item) for item in items]


def write_evaluation_report(report: SpecRuleEvaluationReport, path: str | Path) -> None:
    Path(path).write_text(json.dumps(report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")


def export_training_samples(samples: list[SpecTrainingSample], path: str | Path) -> None:
    Path(path).write_text(
        json.dumps({"samples": [sample.model_dump() for sample in samples]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Spec rule pack utilities")
    subparsers = parser.add_subparsers(dest="command", required=True)

    evaluate_parser = subparsers.add_parser("evaluate", help="Evaluate a rule pack against labeled samples")
    evaluate_parser.add_argument("--rule-pack", required=True)
    evaluate_parser.add_argument("--samples", required=True)
    evaluate_parser.add_argument("--output")

    export_parser = subparsers.add_parser("export-training", help="Export saved training samples")
    export_parser.add_argument("--data-dir", required=True)
    export_parser.add_argument("--output", required=True)

    install_parser = subparsers.add_parser("install", help="Install a validated local rule pack")
    install_parser.add_argument("--data-dir", required=True)
    install_parser.add_argument("--rule-pack", required=True)

    args = parser.parse_args(argv)
    if args.command == "evaluate":
        rule_pack = load_rule_pack_file(args.rule_pack)
        samples = load_evaluation_samples_file(args.samples)
        report = evaluate_spec_rule_pack_samples(rule_pack, samples)
        if args.output:
            write_evaluation_report(report, args.output)
        else:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "export-training":
        from table_stats_tool.storage import LocalStorage

        storage = LocalStorage(Path(args.data_dir))
        export_training_samples(storage.list_spec_training_samples(), args.output)
        return 0
    if args.command == "install":
        from table_stats_tool.storage import LocalStorage

        storage = LocalStorage(Path(args.data_dir))
        storage.save_spec_rule_pack(load_rule_pack_file(args.rule_pack))
        return 0

    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
