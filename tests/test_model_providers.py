"""Azure OpenAI routing for the shared provider layer. Credential-free; HTTP is mocked."""
import json

import httpx
import pytest

from researchrelay.providers import APIReportProvider, ProviderError, request_structured

PROBE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ok", "note"],
                "properties": {"ok": {"type": "boolean"}, "note": {"type": "string"}}}

AZURE = {"AZURE_OPENAI_ENDPOINT": "https://example-resource.openai.azure.com/", "AZURE_OPENAI_API_KEY": "azure-test-secret",
         "DEPLOYMENT_NAME": "my-deployment"}
REPORT = {"body": "# Finding", "findings": ["Evidence"], "citations": [], "assumptions": [], "limitations": [],
          "validation_results": [], "unresolved_questions": [], "next_actions": []}


def azure_env(monkeypatch, **extra):
    for key, value in {**AZURE, **extra}.items():
        monkeypatch.setenv(key, value)


def chat_response(body):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})


def test_azure_uses_env_defaults_v1_route_api_key_header_and_strict_schema(monkeypatch):
    azure_env(monkeypatch)
    seen = []
    def endpoint(request):
        seen.append(request)
        payload = json.loads(request.content)
        assert str(request.url) == "https://example-resource.openai.azure.com/openai/v1/chat/completions"
        assert request.headers["api-key"] == "azure-test-secret" and "authorization" not in request.headers
        assert payload["model"] == "my-deployment"
        assert payload["response_format"]["json_schema"]["strict"] is True
        assert "azure-test-secret" not in request.content.decode()
        return chat_response({"ok": True, "note": "a model"})
    assert request_structured({"provider": "azure-openai"}, "system", "{}", PROBE_SCHEMA, "probe",
                              transport=httpx.MockTransport(endpoint)) == {"ok": True, "note": "a model"}
    assert len(seen) == 1


def test_azure_api_version_selects_the_deployment_route(monkeypatch):
    azure_env(monkeypatch, AZURE_OPENAI_API_VERSION="2024-10-21")
    def endpoint(request):
        assert request.url.path == "/openai/deployments/my-deployment/chat/completions"
        assert request.url.params["api-version"] == "2024-10-21"
        return chat_response(REPORT)
    provider = APIReportProvider({"provider": "azure-openai"}, transport=httpx.MockTransport(endpoint))
    assert provider.generate({"task": {"objective": "Summarize"}}) == REPORT


def test_azure_reports_missing_settings_and_unknown_deployments(monkeypatch):
    with pytest.raises(ProviderError, match="AZURE_OPENAI_ENDPOINT"):
        request_structured({"provider": "azure-openai"}, "s", "{}", PROBE_SCHEMA, "probe")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", AZURE["AZURE_OPENAI_ENDPOINT"])
    with pytest.raises(ProviderError, match="DEPLOYMENT_NAME"):
        request_structured({"provider": "azure-openai"}, "s", "{}", PROBE_SCHEMA, "probe")
    with pytest.raises(ProviderError, match="credential is missing"):
        request_structured({"provider": "azure-openai", "model": "x"}, "s", "{}", PROBE_SCHEMA, "probe")
    azure_env(monkeypatch)
    with pytest.raises(ProviderError, match="deployment name") as error:
        request_structured({"provider": "azure-openai"}, "s", "{}", PROBE_SCHEMA, "probe",
                           transport=httpx.MockTransport(lambda request: httpx.Response(404, json={"error": "azure-test-secret"})))
    assert "azure-test-secret" not in str(error.value)
