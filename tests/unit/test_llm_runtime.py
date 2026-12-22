import asyncio
import json
import httpx
import pytest
from app.agents.llm import LLMClient, ModelError
from app.agents.runtime import AgentRuntime
from app.agents.contracts import Review
from app.core.config import Settings


@pytest.mark.parametrize('provider', ['gemini', 'openai', 'claude', 'local'])
def test_provider_json_transport(provider):
    output = {'action': 'finish', 'output': {'passed': True, 'feedback': [], 'summary': 'Reviewed'}}
    def respond(request):
        body = json.loads(request.content)
        assert 'secret-test-key' not in request.url.query.decode()
        if provider == 'gemini':
            assert request.headers['x-goog-api-key'] == 'secret-test-key'
            assert body['generationConfig']['responseMimeType'] == 'application/json'
            data = {'candidates': [{'content': {'parts': [{'text': json.dumps(output)}]}}]}
        elif provider == 'claude':
            assert request.headers['x-api-key'] == 'secret-test-key'
            data = {'content': [{'type': 'text', 'text': json.dumps(output)}]}
        else:
            assert request.headers['authorization'] == 'Bearer secret-test-key'
            data = {'choices': [{'message': {'content': json.dumps(output)}}]}
        return httpx.Response(200, json=data)
    config = Settings(_env_file=None, LLM_PROVIDER=provider, LLM_API_KEY='secret-test-key', LLM_MODEL='test-model',
                      LLM_BASE_URL='https://provider.test/v1', LLM_MAX_RETRIES=0)
    result = asyncio.run(LLMClient(config, httpx.MockTransport(respond)).complete('Return JSON.', [{'role': 'user', 'content': 'review'}]))
    assert result == output


def test_missing_key_fails_without_network():
    config = Settings(_env_file=None, LLM_API_KEY=None)
    with pytest.raises(ModelError, match='LLM_API_KEY'):
        LLMClient(config).validate_config()


def test_provider_error_does_not_expose_response_or_key():
    config = Settings(_env_file=None, LLM_PROVIDER='openai', LLM_API_KEY='secret-test-key', LLM_MODEL='test-model', LLM_MAX_RETRIES=0)
    client = LLMClient(config, httpx.MockTransport(lambda r: httpx.Response(401, text='secret-test-key')))
    with pytest.raises(ModelError) as caught:
        asyncio.run(client.complete('JSON', [{'role': 'user', 'content': 'test'}]))
    assert 'secret-test-key' not in str(caught.value)
    assert '401' in str(caught.value)


def test_model_selects_tool_and_observes_result():
    class Tools:
        CATALOG = {'lookup': 'Read evidence'}
        calls = []
        async def invoke(self, agent, name, arguments):
            self.calls.append(name)
            return {'evidence': ['source-123']}
        def validate_references(self, output):
            pass
    class Model:
        async def complete(self, system, messages):
            if len(messages) == 1:
                return {'action': 'tool', 'tool': 'lookup', 'arguments': {}}
            assert 'source-123' in messages[-1]['content']
            return {'action': 'finish', 'output': {'passed': True, 'feedback': [], 'summary': 'Evidence checked'}}
    async def emit(*args):
        pass
    tools = Tools()
    result = asyncio.run(AgentRuntime(Model(), tools, emit).run('Reviewer', 'Review', {}, Review, ('lookup',)))
    assert result['passed'] and tools.calls == ['lookup']


def test_forbidden_tool_never_executes(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'AGENT_MAX_STEPS', 2)
    class Tools:
        CATALOG = {}
        async def invoke(self, *args):
            pytest.fail('Forbidden tool executed')
    class Model:
        async def complete(self, *args):
            return {'action': 'tool', 'tool': 'approve_curriculum', 'arguments': {}}
    async def emit(*args):
        pass
    with pytest.raises(ValueError, match='budget'):
        asyncio.run(AgentRuntime(Model(), Tools(), emit).run('Reviewer', 'Review', {}, Review))
