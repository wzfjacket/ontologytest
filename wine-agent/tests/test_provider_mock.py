"""Protocol integration tests against loopback HTTP; no real cloud model is called."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mock_provider import MockProvider
import providers

TOOLS = [
    {'type': 'function', 'function': {'name': 'get_business_context', 'parameters': {'type': 'object', 'properties': {'query': {'type': 'string'}}, 'required': ['query']}}},
    {'type': 'function', 'function': {'name': 'query_wines', 'parameters': {'type': 'object', 'properties': {'expression': {'type': 'string'}, 'limit': {'type': 'integer'}}}}},
]


class ProviderMockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Threaded HTTP fixture shutdown intentionally waits up to 0.5 seconds.
        asyncio.get_running_loop().slow_callback_duration = 2

    def config(self, mock, provider='custom', thinking='auto'):
        return {'provider': provider, 'base_url': mock.base_url, 'api_key': 'test-only-placeholder', 'model': 'mock-wine', 'thinking': thinking, 'max_tokens': 8192}

    async def test_sse_tool_roundtrip_preserves_reasoning(self):
        with MockProvider(scenario='reasoning') as mock:
            cfg = self.config(mock, 'deepseek', 'enabled')
            messages = [{'role': 'user', 'content': '法国的饱满酒体红葡萄酒有哪些？'}]
            for expected, result in [('get_business_context', {'definitions': ['FrenchWine', 'FullBodiedRedWine']}), ('query_wines', {'total': 19, 'rows': [{'wine_id': 1}]})]:
                message = await providers.complete(cfg, messages, TOOLS)
                self.assertEqual(message['tool_calls'][0]['function']['name'], expected)
                self.assertEqual(message['reasoning_content'], 'Mock protocol reasoning marker')
                json.loads(message['tool_calls'][0]['function']['arguments'])
                messages.append(message)
                messages.append({'role': 'tool', 'tool_call_id': message['tool_calls'][0]['id'], 'content': json.dumps(result)})
            answer = await providers.complete(cfg, messages, TOOLS)
            self.assertIn('19', answer['content'])
            self.assertEqual(len(mock.requests), 3)
            self.assertEqual(mock.errors, [])
            self.assertEqual(mock.requests[0]['thinking'], {'type': 'enabled'})

    async def test_live_model_discovery_openai_shape(self):
        with MockProvider() as mock:
            result = await providers.list_models(self.config(mock))
            self.assertEqual(result['models'], ['mock-check', 'mock-wine'])

    async def test_qwen_model_discovery_native_shape(self):
        with MockProvider() as mock:
            cfg = self.config(mock, 'qwen')
            cfg['base_url'] = mock.base_url.removesuffix('/v1') + '/compatible-mode/v1'
            result = await providers.list_models(cfg)
            self.assertEqual(result['models'], ['mock-check', 'mock-wine'])

    async def test_connection_uses_actual_completion(self):
        with MockProvider() as mock:
            result = await providers.test_connection(self.config(mock))
            self.assertTrue(result['ok'])
            self.assertEqual(len(mock.requests), 1)
            self.assertNotIn('tools', mock.requests[0])

    async def test_qwen_thinking_modes_and_automatic_omission(self):
        with MockProvider() as mock:
            await providers.complete(self.config(mock, 'qwen', 'disabled'), [{'role': 'user', 'content': 'test'}])
            self.assertIs(mock.requests[-1]['enable_thinking'], False)
            await providers.complete(self.config(mock, 'qwen', 'auto'), [{'role': 'user', 'content': 'test'}])
            self.assertNotIn('enable_thinking', mock.requests[-1])

    async def test_json_nonstream_response_is_accepted(self):
        with MockProvider(scenario='json') as mock:
            result = await providers.complete(self.config(mock), [{'role': 'user', 'content': 'test'}])
            self.assertIn('连接成功', result['content'])

    async def test_truncated_stream_never_executes_partial_tools(self):
        with MockProvider(scenario='truncated') as mock:
            with self.assertRaisesRegex(ValueError, '未正常结束'):
                await providers.complete(self.config(mock), [{'role': 'user', 'content': 'test'}], TOOLS)

    async def test_length_limit_never_executes_partial_tools(self):
        with MockProvider(scenario='length') as mock:
            with self.assertRaisesRegex(ValueError, '达到上限'):
                await providers.complete(self.config(mock), [{'role': 'user', 'content': 'test'}], TOOLS)

    async def test_credentials_not_echoed_from_provider_error(self):
        with MockProvider(scenario='error') as mock:
            with self.assertRaises(ValueError) as caught:
                await providers.complete(self.config(mock), [{'role': 'user', 'content': 'test'}])
            self.assertIn('401', str(caught.exception))
            self.assertNotIn('secret-that-must-not-leak', str(caught.exception))


@unittest.skipUnless(os.environ.get('WINE_AGENT_INTEGRATION') == '1',
                     'Set WINE_AGENT_INTEGRATION=1 after starting the actual local MCP service.')
class AgentIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_harness_mcp_owl_mysql_with_mock_model(self):
        """Uses real tools/data; only the remote model response is simulated."""
        import agent
        asyncio.get_running_loop().slow_callback_duration = 2
        query = {'expression': 'FrenchWine and FullBodiedRedWine', 'limit': 5}
        with MockProvider(scenario='reasoning', query_args=query) as mock:
            config = {'provider': 'custom', 'base_url': mock.base_url,
                      'api_key': 'test-only-placeholder', 'model': 'mock-wine',
                      'thinking': 'auto', 'max_tokens': 8192}
            # This patch is process-local; never change the user's stored configuration.
            with patch.object(agent, 'settings', return_value=config):
                result = await agent.run_agent('法国的饱满酒体红葡萄酒有哪些？')
            self.assertEqual(result['total'], 19)
            self.assertEqual(len(result['rows']), 5)
            self.assertIn('19', result['answer'])
            names = [item['title'] for item in result['trace'] if item.get('step') == 'mcp']
            self.assertEqual(names, ['get_business_context', 'query_wines'])
            self.assertTrue(result['query_id'])
            self.assertEqual(len(mock.requests), 3)
            self.assertEqual(mock.errors, [])
            self.assertFalse(any('Mock protocol reasoning marker' in str(item) for item in result['trace']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
