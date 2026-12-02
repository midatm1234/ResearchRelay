"""Model clients for the hackathon agent: one structured-JSON call per request.

The organizer picks a provider in the console and pastes its key; the key is
stored encrypted and handed to the client here, never logged or returned.
Every result is validated against the caller's JSON Schema. Transient failures
(timeouts, 429, 5xx) are retried briefly; anything else raises ModelError so
the agent can fall back to its built-in behaviour instead of stalling.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import time
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from jsonschema import Draft202012Validator

PROVIDERS = {
    'offline': {'label': 'Built-in rules (no model)', 'needs_key': False, 'needs_model': False, 'needs_url': False},
    'anthropic': {'label': 'Anthropic (Claude API)', 'needs_key': True, 'needs_model': False, 'needs_url': False},
    'openai': {'label': 'OpenAI', 'needs_key': True, 'needs_model': True, 'needs_url': False},
    'azure-openai': {'label': 'Azure OpenAI', 'needs_key': True, 'needs_model': True, 'needs_url': True},
    'openai-compatible': {'label': 'OpenAI-compatible endpoint (Ollama, vLLM, LM Studio, …)', 'needs_key': False, 'needs_model': True, 'needs_url': True},
    'claude-cli': {'label': 'Claude Code CLI signed in on this server', 'needs_key': False, 'needs_model': False, 'needs_url': False},
}
DEFAULT_MODELS = {'anthropic': 'claude-opus-5-5'}
# Claude models that accept `output_config.effort`, and those that support server-side refusal fallbacks.
EFFORT_PREFIXES = ('claude-opus-5', 'claude-sonnet-5', 'claude-haiku-5', 'claude-fable', 'claude-mythos',
                   'claude-opus-4-8', 'claude-opus-4-7', 'claude-opus-4-6', 'claude-sonnet-4-6')
FALLBACK_MODELS = ('claude-fable-5-2', 'claude-fable-5-1', 'claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5')
RETRYABLE = {'rate_limit', 'unavailable'}


class ModelError(RuntimeError):
    """A safe-to-show failure; provider bodies and keys are never included."""

    def __init__(self, message: str, code: str = 'provider_failure'):
        super().__init__(message)
        self.code = code


@dataclass
class ModelConfig:
    provider: str = 'offline'
    model: str = ''
    base_url: str = ''
    api_key: str = field(default='', repr=False)
    timeout: float = 90.0

    @property
    def label(self) -> str:
        return f'{self.provider}/{self.model or DEFAULT_MODELS.get(self.provider, "default")}'


def validate_config(provider: str, model: str, base_url: str) -> dict:
    """Check the non-secret settings an organizer submits; returns them normalized."""
    if provider not in PROVIDERS:
        raise ValueError(f'Provider must be one of {", ".join(PROVIDERS)}')
    model = (model or '').strip()
    base_url = (base_url or '').strip().rstrip('/')
    if model and (len(model) > 200 or any(ch.isspace() for ch in model)):
        raise ValueError('Model must be a single identifier, such as a model or deployment name')
    if PROVIDERS[provider]['needs_model'] and not model:
        raise ValueError('Enter the model name (for Azure OpenAI, the deployment name)')
    if PROVIDERS[provider]['needs_url'] and not base_url:
        raise ValueError('Enter the endpoint URL for this provider')
    if base_url:
        target = urlparse(base_url)
        if target.username or target.password or target.query or target.fragment or not target.hostname:
            raise ValueError('Endpoint URL must not contain credentials, a query or a fragment')
        if target.scheme != 'https' and not (target.scheme == 'http' and target.hostname in {'127.0.0.1', 'localhost', '::1'}):
            raise ValueError('Use https:// for a remote endpoint (http:// only for a model server on this machine)')
    return {'provider': provider, 'model': model, 'base_url': base_url}


class ModelClient:
    """complete() returns (parsed JSON, usage) or raises ModelError."""

    def __init__(self, config: ModelConfig, transport: httpx.BaseTransport | None = None,
                 anthropic_factory: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.config = config
        self.transport = transport
        self.anthropic_factory = anthropic_factory
        self.sleep = sleep

    def complete(self, system: str, user: str, schema: dict, name: str, max_tokens: int = 16000) -> tuple[dict, dict]:
        provider = self.config.provider
        if provider == 'offline':
            raise ModelError('No model is configured for this event', 'configuration')
        if PROVIDERS[provider]['needs_key'] and not self.config.api_key:
            raise ModelError('Add the API key for this provider under Keys', 'configuration')
        call = {'anthropic': self._anthropic, 'openai': self._openai, 'azure-openai': self._azure,
                'openai-compatible': self._compatible, 'claude-cli': self._claude_cli}[provider]
        delay = 1.0
        for attempt in range(3):
            try:
                result, usage = call(system, user, schema, name, max_tokens)
                break
            except ModelError as error:
                if error.code not in RETRYABLE or attempt == 2:
                    raise
                self.sleep(delay)
                delay *= 3
        if not isinstance(result, dict) or next(Draft202012Validator(schema).iter_errors(result), None) is not None:
            raise ModelError(f'The model answered, but not in the {name} format', 'invalid_output')
        return result, usage

    # ---- Anthropic (official SDK) ----
    def _anthropic(self, system, user, schema, name, max_tokens):
        if self.anthropic_factory is None:
            try:
                import anthropic
            except ImportError:
                raise ModelError('Install the Anthropic SDK on the server: pip install -e ".[anthropic]" in the ResearchRelay folder', 'configuration') from None
            factory = anthropic.Anthropic
        else:
            factory = self.anthropic_factory
            anthropic = None
        client = factory(api_key=self.config.api_key, timeout=self.config.timeout, max_retries=2,
                         **({'base_url': self.config.base_url} if self.config.base_url else {}))
        model = self.config.model or DEFAULT_MODELS['anthropic']
        output_config: dict = {'format': {'type': 'json_schema', 'schema': schema}}
        if model.startswith(EFFORT_PREFIXES):
            output_config['effort'] = 'medium'
        request = dict(model=model, max_tokens=max_tokens, system=system,
                       messages=[{'role': 'user', 'content': user}], output_config=output_config)
        try:
            if model in FALLBACK_MODELS:
                # If a safety classifier declines, the API retries on a suitable model inside the same call.
                response = client.beta.messages.create(**request, betas=['server-side-fallback-2026-07-01'], fallbacks='default')
            else:
                response = client.messages.create(**request)
        except Exception as error:  # map SDK errors without leaking response bodies
            raise _anthropic_error(error, anthropic) from None
        if response.stop_reason == 'refusal':
            raise ModelError('The model declined this request', 'refusal')
        if response.stop_reason == 'max_tokens':
            raise ModelError('The model ran out of output tokens', 'invalid_output')
        text = next((block.text for block in response.content if getattr(block, 'type', '') == 'text'), '')
        usage = getattr(response, 'usage', None)
        return _parse(text), {'input_tokens': getattr(usage, 'input_tokens', 0) or 0, 'output_tokens': getattr(usage, 'output_tokens', 0) or 0}

    # ---- OpenAI-style HTTP providers ----
    def _post(self, url, headers, payload):
        try:
            with httpx.Client(timeout=self.config.timeout, transport=self.transport, trust_env=False) as client:
                response = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException:
            raise ModelError('The model did not answer in time', 'unavailable') from None
        except httpx.HTTPError:
            raise ModelError('Could not reach the model endpoint', 'unavailable') from None
        if response.status_code >= 400:
            code = ('authentication' if response.status_code in {401, 403} else 'rate_limit' if response.status_code == 429
                    else 'unavailable' if response.status_code >= 500 else 'configuration')
            hint = ' Check the endpoint and model or deployment name.' if response.status_code == 404 else ''
            raise ModelError(f'The model provider returned HTTP {response.status_code}.{hint}', code)
        try:
            return response.json()
        except ValueError:
            raise ModelError('The model provider returned something that is not JSON', 'invalid_output') from None

    def _openai(self, system, user, schema, name, max_tokens):
        base = self.config.base_url or 'https://api.openai.com/v1'
        envelope = self._post(base + '/responses', {'Authorization': f'Bearer {self.config.api_key}'}, {
            'model': self.config.model, 'store': False, 'max_output_tokens': max_tokens,
            'input': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            'text': {'format': {'type': 'json_schema', 'name': name, 'schema': schema, 'strict': True}}})
        if envelope.get('status') in {'failed', 'incomplete', 'cancelled'}:
            raise ModelError('The model did not finish its answer', 'invalid_output')
        contents = [part for item in envelope.get('output', []) if item.get('type') == 'message' for part in item.get('content', [])]
        if any(part.get('type') == 'refusal' for part in contents):
            raise ModelError('The model declined this request', 'refusal')
        text = ''.join(part.get('text', '') for part in contents if part.get('type') == 'output_text')
        usage = envelope.get('usage') or {}
        return _parse(text), {'input_tokens': usage.get('input_tokens', 0), 'output_tokens': usage.get('output_tokens', 0)}

    def _chat(self, url, headers, system, user, schema, name, max_tokens, strict):
        # No token-limit field: older deployments reject max_completion_tokens and newer ones reject max_tokens.
        payload = {'model': self.config.model,
                   'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
        if strict:
            payload['response_format'] = {'type': 'json_schema', 'json_schema': {'name': name, 'schema': schema, 'strict': True}}
        else:
            payload['messages'][0]['content'] += '\n\nRespond with one JSON object matching this JSON Schema:\n' + json.dumps(schema)
            payload['response_format'] = {'type': 'json_object'}
        envelope = self._post(url, headers, payload)
        try:
            message = envelope['choices'][0]['message']
        except (KeyError, IndexError, TypeError):
            raise ModelError('The model provider returned an unexpected response', 'invalid_output') from None
        if message.get('refusal'):
            raise ModelError('The model declined this request', 'refusal')
        usage = envelope.get('usage') or {}
        return _parse(message.get('content') or ''), {'input_tokens': usage.get('prompt_tokens', 0), 'output_tokens': usage.get('completion_tokens', 0)}

    def _azure(self, system, user, schema, name, max_tokens):
        base = self.config.base_url
        route = (base if base.endswith('/openai/v1') else base + '/openai/v1') + '/chat/completions'
        return self._chat(route, {'api-key': self.config.api_key}, system, user, schema, name, max_tokens, strict=True)

    def _compatible(self, system, user, schema, name, max_tokens):
        headers = {'Authorization': f'Bearer {self.config.api_key}'} if self.config.api_key else {}
        return self._chat(self.config.base_url + '/chat/completions', headers, system, user, schema, name, max_tokens, strict=False)

    def _claude_cli(self, system, user, schema, name, max_tokens):
        from ..providers import ProviderError, complete_structured
        profile = {'provider': 'claude-cli', **({'model': self.config.model} if self.config.model else {})}
        try:
            return complete_structured(profile, system, user, schema, name, timeout=int(self.config.timeout)), {}
        except ProviderError as error:
            raise ModelError(str(error), 'invalid_output' if error.code == 'invalid_output' else 'unavailable'
                             if error.code == 'unavailable' else 'configuration') from None


def _parse(text: str) -> dict:
    text = (text or '').strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1] if '\n' in text else ''
        text = text.rsplit('```', 1)[0]
    start, end = text.find('{'), text.rfind('}')
    try:
        return json.loads(text[start:end+1]) if start >= 0 and end > start else json.loads(text)
    except ValueError:
        raise ModelError('The model answer was not valid JSON', 'invalid_output') from None


def _anthropic_error(error: Exception, module: Any) -> ModelError:
    status = getattr(error, 'status_code', None)
    name = type(error).__name__
    if status in {401, 403} or name in {'AuthenticationError', 'PermissionDeniedError'}:
        return ModelError('Anthropic rejected the API key or model access', 'authentication')
    if status == 429 or name == 'RateLimitError':
        return ModelError('Anthropic rate limit reached', 'rate_limit')
    if (isinstance(status, int) and status >= 500) or name in {'APIConnectionError', 'APITimeoutError', 'InternalServerError'}:
        return ModelError('Anthropic is unavailable or did not answer in time', 'unavailable')
    if status in {400, 404} or name in {'BadRequestError', 'NotFoundError'}:
        return ModelError('Anthropic rejected the request; check the model name', 'configuration')
    return ModelError('The Anthropic call failed', 'provider_failure')
