"""Model clients: request shapes, retries, error mapping. Credential-free; HTTP and the Anthropic SDK are faked."""
import json
from types import SimpleNamespace

import httpx
import pytest

from researchrelay.hackathon.agent import PROBE_SCHEMA, TUTOR_SCHEMA, review_schema
from researchrelay.hackathon.llm import ModelClient, ModelConfig, ModelError, validate_config
from researchrelay.hackathon.schedule import DEFAULT_RUBRIC

KEY = 'sk-test-secret-value-123456789'
OK = {'ok': True, 'note': 'ready'}


def client(provider, handler=None, **config):
    return ModelClient(ModelConfig(provider=provider, api_key=KEY, **config),
                       transport=httpx.MockTransport(handler) if handler else None, sleep=lambda s: None)


def chat(body):
    return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(body)}}], 'usage': {'prompt_tokens': 7, 'completion_tokens': 3}})


def test_schemas_are_strict_mode_compatible():
    def check(schema):
        if schema.get('type') == 'object':
            assert schema['additionalProperties'] is False and set(schema['required']) == set(schema['properties'])
            for value in schema['properties'].values():
                check(value)
        if schema.get('type') == 'array':
            check(schema['items'])
        assert not {'minimum', 'maximum', 'minLength', 'maxLength', 'maxItems'} & set(schema)
    for schema in (TUTOR_SCHEMA, PROBE_SCHEMA, review_schema(DEFAULT_RUBRIC)):
        check(schema)


def test_openai_responses_request_and_usage():
    def handler(request):
        assert str(request.url) == 'https://api.openai.com/v1/responses'
        assert request.headers['authorization'] == f'Bearer {KEY}'
        body = json.loads(request.content)
        assert body['model'] == 'gpt-test' and body['store'] is False
        assert body['text']['format']['strict'] is True and body['text']['format']['schema'] == PROBE_SCHEMA
        return httpx.Response(200, json={'status': 'completed', 'usage': {'input_tokens': 12, 'output_tokens': 4},
                                         'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(OK)}]}]})
    assert client('openai', handler, model='gpt-test').complete('s', '{}', PROBE_SCHEMA, 'probe') == (OK, {'input_tokens': 12, 'output_tokens': 4})


def test_azure_uses_v1_route_and_api_key_header():
    def handler(request):
        assert str(request.url) == 'https://res.openai.azure.com/openai/v1/chat/completions'
        assert request.headers['api-key'] == KEY and 'authorization' not in request.headers
        body = json.loads(request.content)
        assert body['model'] == 'my-deployment' and body['response_format']['json_schema']['strict'] is True
        assert 'max_tokens' not in body and 'max_completion_tokens' not in body
        return chat(OK)
    result, usage = client('azure-openai', handler, model='my-deployment', base_url='https://res.openai.azure.com').complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert result == OK and usage == {'input_tokens': 7, 'output_tokens': 3}


def test_compatible_endpoint_embeds_the_schema_and_tolerates_fences():
    def handler(request):
        body = json.loads(request.content)
        assert body['response_format'] == {'type': 'json_object'} and 'JSON Schema' in body['messages'][0]['content']
        assert 'authorization' in request.headers
        return httpx.Response(200, json={'choices': [{'message': {'content': '```json\n' + json.dumps(OK) + '\n```'}}]})
    assert client('openai-compatible', handler, model='llama', base_url='http://127.0.0.1:11434/v1').complete('s', '{}', PROBE_SCHEMA, 'probe')[0] == OK


def test_transient_errors_retry_but_auth_errors_do_not():
    attempts = []

    def flaky(request):
        attempts.append(1)
        return httpx.Response(429 if len(attempts) < 3 else 200, json={'choices': [{'message': {'content': json.dumps(OK)}}]})
    assert client('openai-compatible', flaky, model='m', base_url='http://localhost:1/v1').complete('s', '{}', PROBE_SCHEMA, 'probe')[0] == OK
    assert len(attempts) == 3
    denied = []

    def unauthorized(request):
        denied.append(1)
        return httpx.Response(401, json={'error': KEY})
    with pytest.raises(ModelError) as error:
        client('openai', unauthorized, model='m').complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert error.value.code == 'authentication' and len(denied) == 1 and KEY not in str(error.value)


def test_invalid_output_and_missing_settings():
    with pytest.raises(ModelError, match='not in the probe format'):
        client('openai-compatible', lambda r: chat({'ok': 'yes'}), model='m', base_url='http://localhost:1/v1').complete('s', '{}', PROBE_SCHEMA, 'probe')
    with pytest.raises(ModelError, match='not valid JSON'):
        client('openai-compatible', lambda r: httpx.Response(200, json={'choices': [{'message': {'content': 'nope'}}]}),
               model='m', base_url='http://localhost:1/v1').complete('s', '{}', PROBE_SCHEMA, 'probe')
    with pytest.raises(ModelError, match='API key'):
        ModelClient(ModelConfig(provider='openai', model='m')).complete('s', '{}', PROBE_SCHEMA, 'probe')
    with pytest.raises(ModelError) as error:
        ModelClient(ModelConfig()).complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert error.value.code == 'configuration'
    assert 'api_key' not in repr(ModelConfig(api_key=KEY)) and KEY not in repr(ModelConfig(api_key=KEY))


def test_config_validation():
    assert validate_config('anthropic', '', '')['model'] == ''
    for provider, model, url, message in [('nope', '', '', 'Provider'), ('openai', '', '', 'model'), ('azure-openai', 'd', '', 'endpoint'),
                                          ('openai-compatible', 'm', 'http://10.1.1.1/v1', 'https'),
                                          ('openai-compatible', 'm', 'https://user:pw@host/v1', 'credentials'),
                                          ('openai', 'two words', '', 'single identifier')]:
        with pytest.raises(ValueError, match=message):
            validate_config(provider, model, url)


class FakeAnthropic:
    def __init__(self, response=None, error=None):
        self.requests = []
        self.response, self.error = response, error
        self.messages = SimpleNamespace(create=self.create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def __call__(self, **options):
        self.options = options
        return self

    def create(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return self.response


def anthropic_response(body, stop='end_turn'):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type='thinking', thinking=''), SimpleNamespace(type='text', text=json.dumps(body))],
                           usage=SimpleNamespace(input_tokens=30, output_tokens=8))


def test_anthropic_uses_structured_output_default_model_and_fallbacks():
    fake = FakeAnthropic(anthropic_response(OK))
    model = ModelClient(ModelConfig(provider='anthropic', api_key=KEY), anthropic_factory=fake)
    assert model.complete('system text', '{"x":1}', PROBE_SCHEMA, 'probe') == (OK, {'input_tokens': 30, 'output_tokens': 8})
    request = fake.requests[0]
    assert fake.options['api_key'] == KEY and request['model'] == 'claude-opus-5-5'
    assert request['output_config']['format'] == {'type': 'json_schema', 'schema': PROBE_SCHEMA}
    assert request['output_config']['effort'] == 'medium' and request['system'] == 'system text'
    assert request['fallbacks'] == 'default' and request['betas'] == ['server-side-fallback-2026-07-01']
    assert 'tool_choice' not in request
    older = FakeAnthropic(anthropic_response(OK))
    ModelClient(ModelConfig(provider='anthropic', model='claude-haiku-4-5', api_key=KEY), anthropic_factory=older).complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert 'fallbacks' not in older.requests[0] and 'effort' not in older.requests[0]['output_config']


def test_anthropic_refusals_and_errors_map_to_safe_codes():
    refused = FakeAnthropic(anthropic_response(OK, stop='refusal'))
    with pytest.raises(ModelError) as error:
        ModelClient(ModelConfig(provider='anthropic', api_key=KEY), anthropic_factory=refused).complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert error.value.code == 'refusal'

    class RateLimitError(Exception):
        status_code = 429
    limited = FakeAnthropic(error=RateLimitError('slow down ' + KEY))
    with pytest.raises(ModelError) as error:
        ModelClient(ModelConfig(provider='anthropic', api_key=KEY), anthropic_factory=limited, sleep=lambda s: None).complete('s', '{}', PROBE_SCHEMA, 'probe')
    assert error.value.code == 'rate_limit' and len(limited.requests) == 3 and KEY not in str(error.value)
