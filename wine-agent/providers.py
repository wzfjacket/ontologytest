"""OpenAI-compatible model transport; no provider credentials are logged.

Official references checked on 2026-12-04:
https://api-docs.deepseek.com/guides/thinking_mode/
https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/
https://help.aliyun.com/zh/model-studio/list-models
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

import httpx

TIMEOUT = httpx.Timeout(connect=15, read=180, write=30, pool=15)
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def _connection(config):
    base = str(config.get('base_url', '')).strip().rstrip('/')
    parsed = urlparse(base)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('请填写正确的 HTTP(S) Base URL，不能包含账号或查询参数。')
    if base.endswith(('/chat/completions', '/models')):
        raise ValueError('请填写 Base URL，去掉末尾的 /chat/completions 或 /models。')
    key = str(config.get('api_key') or '').strip()
    if config.get('provider') in ('qwen', 'deepseek') and not key:
        raise ValueError('请先在模型设置中填写 API Key。')
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    return base, headers


def _thinking_mode(value):
    if isinstance(value, bool):
        return 'enabled' if value else 'disabled'
    mode = str(value or 'auto').lower()
    if mode not in ('auto', 'enabled', 'disabled'):
        raise ValueError('思考模式应为 auto、enabled 或 disabled。')
    return mode


async def _response_error(response):
    """Map upstream errors to bounded, credential-free messages."""
    raw = (await response.aread())[:20000].decode('utf-8', errors='replace').lower()
    status = response.status_code
    messages = {
        401: '模型接口鉴权失败（401）。请检查 API Key 及其所属地域、计费通道。',
        403: '模型接口拒绝访问（403）。请检查模型授权、地域和 API Key 权限。',
        404: '模型或接口不存在（404）。请检查 Base URL 和模型名称。',
        429: '模型接口请求过于频繁或额度不足（429）。请检查账户余额或稍后重试。',
    }
    if status in messages:
        return ValueError(messages[status])
    if status == 400:
        if 'restricted to true' in raw or ('enable_thinking' in raw and 'only' in raw and 'true' in raw):
            return ValueError('该模型仅支持思考模式。请将思考模式设为“开启”或“模型默认”。')
        if 'model' in raw and any(x in raw for x in ('not exist', 'not found', 'invalid', 'unsupported')):
            return ValueError('模型名称无效或当前账号无法使用。请刷新模型列表，或填写供应商支持的完整模型名称。')
        if 'tool' in raw and any(x in raw for x in ('not support', 'unsupported')):
            return ValueError('该模型或接口不支持当前工具调用参数。请选择支持 Function Calling 的文本模型。')
        if 'reasoning_content' in raw:
            return ValueError('模型要求完整的工具调用思考上下文。请新建对话后重试。')
        return ValueError('模型接口参数校验失败（400）。请检查模型名称、思考模式及 Function Calling 支持情况。')
    if status >= 500:
        return ValueError('模型供应商暂时异常（HTTP %s），请稍后重试。' % status)
    return ValueError('模型接口请求失败（HTTP %s）。请检查接口配置。' % status)


def _clean_message(message):
    if not isinstance(message, dict):
        raise ValueError('模型接口未返回有效的 assistant 消息。')
    result = {'role': 'assistant', 'content': message.get('content')}
    if result['content'] is not None and not isinstance(result['content'], str):
        raise ValueError('模型返回了不支持的消息格式，请选择文本聊天模型。')
    calls = message.get('tool_calls')
    if calls:
        if not isinstance(calls, list) or len(calls) > 20:
            raise ValueError('模型返回的工具调用数量或格式无效。')
        result['tool_calls'] = []
        for call in calls:
            function = call.get('function', {})
            if not call.get('id') or not function.get('name') or not isinstance(function.get('arguments'), str):
                raise ValueError('模型返回了不完整的工具调用，请重试。')
            result['tool_calls'].append({
                'id': call['id'], 'type': 'function',
                'function': {'name': function['name'], 'arguments': function['arguments']},
            })
    # Required for thinking-mode tool round trips; callers must not display this field.
    if isinstance(message.get('reasoning_content'), str):
        result['reasoning_content'] = message['reasoning_content']
    if not result.get('tool_calls') and not result.get('content'):
        raise ValueError('模型没有返回回答或工具调用；可能输出上限不足，请增加最大输出或重试。')
    return result


async def complete(config, messages, tools=None):
    """Return one complete assistant message, aggregating streamed tool calls."""
    base, headers = _connection(config)
    model = str(config.get('model') or '').strip()
    if not model:
        raise ValueError('请先填写模型名称。')
    try:
        max_tokens = max(256, min(32768, int(config.get('max_tokens') or 8192)))
    except (TypeError, ValueError):
        raise ValueError('最大输出 Token 数应为整数。') from None
    body = {'model': model, 'messages': messages, 'stream': True, 'max_tokens': max_tokens}
    if tools:
        body.update(tools=tools, tool_choice='auto')
    mode = _thinking_mode(config.get('thinking', 'auto'))
    if mode != 'auto':
        if config.get('provider') == 'qwen':
            body['enable_thinking'] = mode == 'enabled'
        elif config.get('provider') == 'deepseek':
            body['thinking'] = {'type': mode}
        # Custom endpoints have no universal thinking extension; omit both.
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            async with client.stream('POST', base + '/chat/completions', headers=headers, json=body) as response:
                if response.status_code != 200:
                    raise await _response_error(response)
                if 'application/json' in response.headers.get('content-type', ''):
                    raw = await response.aread()
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise ValueError('模型响应过大，请缩小查询范围。')
                    payload = json.loads(raw)
                    choice = payload.get('choices', [{}])[0]
                    if choice.get('finish_reason') == 'length':
                        raise ValueError('模型输出达到上限，回答或工具参数不完整。请增加最大输出后重试。')
                    return _clean_message(choice.get('message'))
                chunks = {'role': 'assistant', 'content': '', 'reasoning_content': ''}
                calls, total_bytes, event_lines = {}, 0, []
                finish_reason, saw_choice = None, False

                def consume(event):
                    nonlocal finish_reason, saw_choice
                    if not event or event == '[DONE]':
                        return
                    data = json.loads(event)
                    if 'error' in data:
                        raise ValueError('模型在生成过程中返回错误，请检查配置或稍后重试。')
                    for choice in data.get('choices', []):
                        if choice.get('index', 0) != 0:
                            continue
                        saw_choice = True
                        finish_reason = choice.get('finish_reason') or finish_reason
                        delta = choice.get('delta', {})
                        for field in ('content', 'reasoning_content'):
                            if isinstance(delta.get(field), str):
                                chunks[field] += delta[field]
                        for fragment in delta.get('tool_calls') or []:
                            index = fragment.get('index', 0)
                            if not isinstance(index, int) or index < 0 or index > 19:
                                raise ValueError('模型返回的工具调用索引无效。')
                            call = calls.setdefault(index, {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                            if fragment.get('id'):
                                call['id'] += fragment['id']
                            for field in ('name', 'arguments'):
                                value = fragment.get('function', {}).get(field)
                                if isinstance(value, str):
                                    call['function'][field] += value

                async for line in response.aiter_lines():
                    total_bytes += len(line.encode('utf-8'))
                    if total_bytes > MAX_RESPONSE_BYTES:
                        raise ValueError('模型响应过大，请缩小查询范围。')
                    if not line:
                        if event_lines:
                            consume('\n'.join(event_lines)); event_lines = []
                    elif line.startswith('data:'):
                        event_lines.append(line[5:].lstrip())
                if event_lines:
                    consume('\n'.join(event_lines))
                if not saw_choice:
                    raise ValueError('模型接口未返回可识别的聊天响应，请检查接口协议。')
                if finish_reason == 'length':
                    raise ValueError('模型输出达到上限，回答或工具参数不完整。请增加最大输出后重试。')
                if finish_reason not in ('stop', 'tool_calls', 'function_call'):
                    raise ValueError('模型响应未正常结束，可能网络中断；本次不执行未完整接收的工具调用。')
                if calls:
                    chunks['tool_calls'] = [calls[index] for index in sorted(calls)]
                    if not chunks['content']:
                        chunks['content'] = None
                return _clean_message(chunks)
    except httpx.TimeoutException:
        raise ValueError('模型接口连接或生成超时，请检查网络，或换用更快的模型。') from None
    except httpx.HTTPError:
        raise ValueError('无法连接模型接口，请检查 Base URL、网络和代理设置。') from None
    except (json.JSONDecodeError, IndexError, KeyError, TypeError):
        raise ValueError('模型接口返回格式异常，请确认使用 OpenAI 兼容的 Chat Completions 接口。') from None


async def list_models(config):
    """Discover live model IDs; never silently substitute a hard-coded catalog."""
    base, headers = _connection(config)
    qwen_native = config.get('provider') == 'qwen' and base.endswith('/compatible-mode/v1')
    paths = [(base[:-len('/compatible-mode/v1')] + '/api/v1/models', True)] if qwen_native else []
    paths.append((base + '/models', False))
    errors = []
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            for url, native in paths:
                models = []
                for page in range(1, 21):
                    params = {'providers': 'qwen', 'features': 'function-calling', 'page_no': page, 'page_size': 100} if native else None
                    response = await client.get(url, headers=headers, params=params)
                    if response.status_code != 200:
                        errors.append(str(await _response_error(response)))
                        break
                    if len(response.content) > MAX_RESPONSE_BYTES:
                        raise ValueError('模型列表响应过大，请手动填写模型名称。')
                    payload = response.json()
                    if native:
                        output = payload.get('output') or {}
                        entries = output.get('models', [])
                        models.extend(item['model'] for item in entries if isinstance(item, dict) and isinstance(item.get('model'), str))
                        if not entries or page * 100 >= int(output.get('total', len(entries))):
                            break
                    else:
                        entries = payload.get('data', [])
                        models.extend(item['id'] for item in entries if isinstance(item, dict) and isinstance(item.get('id'), str))
                        break
                if models:
                    return {'models': sorted(set(models))}
            prefix = errors[0] + ' ' if errors else ''
            raise ValueError(prefix + '当前接口未提供可读取的模型列表；仍可手动填写模型名称并测试连接。')
    except httpx.TimeoutException:
        raise ValueError('读取模型列表超时；可手动填写模型名称并测试连接。') from None
    except httpx.HTTPError:
        raise ValueError('无法连接模型列表接口；请检查地址，或手动填写模型名称。') from None
    except (json.JSONDecodeError, TypeError, KeyError):
        raise ValueError('模型列表格式不兼容；可手动填写模型名称并测试连接。') from None


async def test_connection(config):
    """Small real completion, not a model-list-only credentials check."""
    probe = dict(config)
    probe['max_tokens'] = 1024
    answer = await complete(probe, [{'role': 'user', 'content': '请只回复：连接成功。无需解释。'}])
    if not answer.get('content'):
        raise ValueError('接口已响应，但没有返回文本；请确认该模型支持文本聊天。')
    return {'ok': True, 'message': '模型已完成一次实际文本调用，连接成功。'}
