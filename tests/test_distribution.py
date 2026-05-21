from pathlib import Path

from fastapi.testclient import TestClient

from table_stats_tool.main import create_app
from table_stats_tool.runtime import resolve_runtime_config


class _StubAiService:
    def generate_rule(self, natural_language_request, columns, sample_rows):
        raise AssertionError("AI generation should not be called in distribution tests")


def test_runtime_config_defaults_to_localappdata(monkeypatch, tmp_path):
    local_app_data = tmp_path / "LocalAppData"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    monkeypatch.delenv("TABLE_STATS_DATA_DIR", raising=False)
    monkeypatch.delenv("TABLE_STATS_HOST", raising=False)
    monkeypatch.delenv("TABLE_STATS_PORT", raising=False)

    config = resolve_runtime_config()

    assert config.host == "127.0.0.1"
    assert config.preferred_port == 8124
    assert config.data_dir == local_app_data / "TableStatsTool" / "data"


def test_runtime_config_honors_environment_overrides(monkeypatch, tmp_path):
    explicit_dir = tmp_path / "shared-data"
    monkeypatch.setenv("TABLE_STATS_DATA_DIR", str(explicit_dir))
    monkeypatch.setenv("TABLE_STATS_HOST", "127.0.0.2")
    monkeypatch.setenv("TABLE_STATS_PORT", "9234")

    config = resolve_runtime_config()

    assert config.host == "127.0.0.2"
    assert config.preferred_port == 9234
    assert config.data_dir == explicit_dir


def test_health_endpoint_reports_ok(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=_StubAiService()))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_default_template_is_seeded_once_and_not_recreated_after_deletion(tmp_path):
    client = TestClient(create_app(tmp_path, ai_service=_StubAiService()))

    first_list = client.get("/api/templates")
    assert first_list.status_code == 200
    payload = first_list.json()
    assert [template["name"] for template in payload] == ["拼多多袜子月度统计"]
    assert payload[0]["dataset_id"] is None
    assert payload[0]["group_by"] == ["商家编码-商品维度"]

    delete_response = client.delete(f'/api/templates/{payload[0]["id"]}')
    assert delete_response.status_code == 200
    assert client.get("/api/templates").json() == []

    second_client = TestClient(create_app(tmp_path, ai_service=_StubAiService()))
    assert second_client.get("/api/templates").json() == []


def test_windows_packaging_artifacts_exist():
    repo_root = Path(__file__).resolve().parents[1]

    assert (repo_root / "windows" / "build_installer.ps1").exists()
    assert (repo_root / "windows" / "table_stats_tool_launcher.py").exists()
    assert (repo_root / "windows" / "table_stats_tool.spec").exists()
    assert (repo_root / "windows" / "installer.iss").exists()


def test_windows_packaging_script_stages_extract_templates_and_settings():
    script_text = (Path(__file__).resolve().parents[1] / "windows" / "build_installer.ps1").read_text(encoding="utf-8")

    assert "extract_templates" in script_text
    assert "extract_template_settings.json" in script_text
