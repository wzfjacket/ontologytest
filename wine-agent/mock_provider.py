"""Deterministic local test double, never a real Qwen/DeepSeek model.

Run: python mock_provider.py --port 18766
Only loopback is supported. Tests may use MockProvider() with an ephemeral port.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


class MockProvider:
    def __init__(self, port=0, scenario='wine', query_args=None):
        self.scenario = scenario
        self.query_args = query_args or {'expression': 'FrenchWine and FullBodiedRedWine', 'limit': 5}
        self.requests = []
        self.errors = []
        self._lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *_):
                pass

            def send_json(self, status, payload):
                data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = urlparse(self.path).path
                if path.endswith('/api/v1/models'):
                    self.send_json(200, {'success': True, 'output': {'total': 2, 'page_no': 1, 'models': [{'model': 'mock-wine'}, {'model': 'mock-check'}]}})
                elif path.endswith('/models'):
                    self.send_json(200, {'object': 'list', 'data': [{'id': 'mock-wine', 'object': 'model'}, {'id': 'mock-check', 'object': 'model'}]})
                elif path == '/health':
                    self.send_json(200, {'ok': True, 'mock': True})
                else:
                    self.send_json(404, {'error': {'message': 'mock endpoint not found'}})

            def do_POST(self):
                if not urlparse(self.path).path.endswith('/chat/completions'):
                    self.send_json(404, {'error': {'message': 'mock endpoint not found'}})
                    return
                try:
                    length = int(self.headers.get('Content-Length', 0))
                    if length > 4 * 1024 * 1024:
                        raise ValueError('request too large')
                    request = json.loads(self.rfile.read(length))
                    # Capture protocol payload only, never Authorization headers.
                    with provider._lock:
                        provider.requests.append(request)
                    response, finish = provider.reply(request)
                except (ValueError, KeyError, TypeError) as exc:
                    with provider._lock:
                        provider.errors.append(str(exc))
                    self.send_json(400, {'error': {'message': str(exc)}})
                    return
                if provider.scenario == 'error':
                    self.send_json(401, {'error': {'message': 'Credentials rejected: secret-that-must-not-leak'}})
                elif request.get('stream') and provider.scenario != 'json':
                    events = []
                    def event(delta, reason=None):
                        payload = {'id': 'mock-completion', 'object': 'chat.completion.chunk', 'model': request.get('model'), 'choices': [{'index': 0, 'delta': delta, 'finish_reason': reason}]}
                        events.append('data: ' + json.dumps(payload, ensure_ascii=False) + '\n\n')
                    event({'role': 'assistant'})
                    if response.get('reasoning_content'):
                        event({'reasoning_content': response['reasoning_content']})
                    if response.get('tool_calls'):
                        for index, call in enumerate(response['tool_calls']):
                            args = call['function']['arguments']
                            split = max(1, len(args) // 2)
                            event({'tool_calls': [{'index': index, 'id': call['id'], 'type': 'function', 'function': {'name': call['function']['name'], 'arguments': args[:split]}}]})
                            event({'tool_calls': [{'index': index, 'function': {'arguments': args[split:]}}]})
                    elif response.get('content'):
                        text = response['content']; split = max(1, len(text) // 2)
                        event({'content': text[:split]}); event({'content': text[split:]})
                    if provider.scenario != 'truncated':
                        event({}, 'length' if provider.scenario == 'length' else finish)
                        events.append('data: [DONE]\n\n')
                    encoded = ''.join(events).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                    self.send_header('Content-Length', str(len(encoded)))
                    self.end_headers()
                    self.wfile.write(encoded)
                else:
                    self.send_json(200, {'id': 'mock-completion', 'object': 'chat.completion', 'created': int(time.time()), 'model': request.get('model'), 'choices': [{'index': 0, 'message': response, 'finish_reason': finish}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 10, 'total_tokens': 20}})

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        self.base_url = 'http://127.0.0.1:%s/v1' % self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def reply(self, request):
        messages = request.get('messages', [])
        tools = request.get('tools') or []
        if not tools:
            return {'role': 'assistant', 'content': '连接成功（本地模拟接口）。'}, 'stop'
        names = {tool['function']['name'] for tool in tools}
        if not {'get_business_context', 'query_wines'}.issubset(names):
            raise ValueError('mock requires declared context and query tools')
        # Enforce one immediate tool-result message for every generated call.
        for index, message in enumerate(messages):
            calls = message.get('tool_calls') or []
            if not calls:
                continue
            expected = {call['id'] for call in calls}
            following = messages[index + 1:index + 1 + len(calls)]
            actual = {item.get('tool_call_id') for item in following if item.get('role') == 'tool'}
            if actual != expected:
                raise ValueError('tool call/result pairing mismatch')
            if self.scenario == 'reasoning' and message.get('reasoning_content') != 'Mock protocol reasoning marker':
                raise ValueError('reasoning_content missing from tool roundtrip')
        tool_messages = [m for m in messages if m.get('role') == 'tool']
        if not tool_messages:
            descriptor = next(t['function'] for t in tools if t['function']['name'] == 'get_business_context')
            props = descriptor.get('parameters', {}).get('properties', {})
            field = 'query' if 'query' in props else 'question' if 'question' in props else 'terms' if 'terms' in props else None
            arguments = {field: ['FrenchWine', 'FullBodiedRedWine'] if field == 'terms' else '法国的饱满酒体红葡萄酒'} if field else {}
            function = 'get_business_context'; call_id = 'mock-context-1'
        elif len(tool_messages) == 1:
            arguments = self.query_args
            function = 'query_wines'; call_id = 'mock-query-1'
        else:
            latest = json.loads(tool_messages[-1]['content'])
            total = latest.get('total', latest.get('count', '工具已返回'))
            return {'role': 'assistant', 'content': '本地模拟模型测试完成：已调用本体上下文和酒款查询工具，工具返回总数 %s。此回答用于协议测试，非真实云模型。' % total}, 'stop'
        message = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': call_id, 'type': 'function', 'function': {'name': function, 'arguments': json.dumps(arguments, ensure_ascii=False)}}]}
        if self.scenario == 'reasoning':
            message['reasoning_content'] = 'Mock protocol reasoning marker'
        return message, 'tool_calls'

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=3)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Local protocol test double, not a real model.')
    parser.add_argument('--port', type=int, default=18766)
    args = parser.parse_args()
    with MockProvider(args.port) as mock:
        print('MOCK ONLY: ' + mock.base_url, flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
