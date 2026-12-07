from pathlib import Path
import json, threading, os
from urllib.parse import urlparse
import win32crypt

APP_DIR=Path(__file__).resolve().parent
STATE_DIR=APP_DIR/'state'; STATE_DIR.mkdir(exist_ok=True)
PORT=int(os.environ.get('WINE_AGENT_PORT','8766'))
BASE_URL=f'http://127.0.0.1:{PORT}'
ONTOLOGY_PATH=APP_DIR.parent/'WineLearning.owl'
_lock=threading.RLock()
PROVIDERS=[
 {'id':'qwen','name':'千问 / 阿里云百炼','base_url':'https://dashscope.aliyuncs.com/compatible-mode/v1','models':['qwen4-max','qwen3.8-max'],'help_url':'https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope'},
 {'id':'deepseek','name':'DeepSeek','base_url':'https://api.deepseek.com','models':['deepseek-flash','deepseek-v4-pro'],'help_url':'https://api-docs.deepseek.com/'},
 {'id':'custom','name':'自定义兼容接口 / 内网模型','base_url':'http://127.0.0.1:8000/v1','models':[],'help_url':''},
]

def read_secrets():
    with _lock:
        path=STATE_DIR/'secrets.dpapi'
        if not path.exists():return {}
        try:return json.loads(win32crypt.CryptUnprotectData(path.read_bytes(),None,None,None,0)[1])
        except Exception:raise RuntimeError('无法解密本机配置，请使用创建配置的 Windows 用户运行。') from None

def write_secrets(value):
    with _lock:
        encrypted=win32crypt.CryptProtectData(json.dumps(value,ensure_ascii=False).encode('utf-8'),'Wine Agent configuration',None,None,None,0)
        tmp=STATE_DIR/'secrets.tmp';tmp.write_bytes(encrypted);tmp.replace(STATE_DIR/'secrets.dpapi')

def set_secret(name,value):
    with _lock:
        all_=read_secrets();all_[name]=value;write_secrets(all_)

def get_secret(name,default=None):return read_secrets().get(name,default)

def validate_endpoint(value):
    value=value.strip().rstrip('/')
    parsed=urlparse(value)
    if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('接口地址应为 HTTP(S) Base URL，不含账号、查询参数或 /chat/completions。')
    if value.endswith('/chat/completions') or value.endswith('/models'):raise ValueError('请填写 Base URL，去掉末尾的 /chat/completions 或 /models。')
    if len(value)>512:raise ValueError('接口地址过长。')
    return value

def settings(overrides=None,include_key=False):
    all_=get_secret('models',{'active':'qwen','profiles':{}})
    overrides=overrides or {};provider=overrides.get('provider') or all_.get('active','qwen')
    preset=next((p for p in PROVIDERS if p['id']==provider),None)
    if not preset:raise ValueError('未知模型供应商。')
    current={'provider':provider,'base_url':preset['base_url'],'model':(preset['models'] or [''])[0],'api_key':'','thinking':'auto','max_tokens':8192}
    current.update(all_.get('profiles',{}).get(provider,{}))
    for key in ['base_url','model','thinking','max_tokens']:
        if key in overrides:current[key]=overrides[key]
    if overrides.get('api_key'):current['api_key']=str(overrides['api_key']).strip()
    if overrides.get('clear_key'):current['api_key']=''
    current['base_url']=validate_endpoint(str(current['base_url']))
    current['model']=str(current['model']).strip()
    if len(current['model'])>200:raise ValueError('模型名称过长。')
    current['max_tokens']=max(256,min(16384,int(current['max_tokens'])))
    if isinstance(current['thinking'],bool):current['thinking']='enabled' if current['thinking'] else 'disabled'
    if current['thinking'] not in ['auto','enabled','disabled']:raise ValueError('思考模式必须为 auto、enabled 或 disabled。')
    current['has_api_key']=bool(current['api_key'])
    if not include_key:current.pop('api_key',None);current['providers']=PROVIDERS
    return current

def save_settings(payload):
    current=settings(payload,include_key=True)
    if not current['model']:raise ValueError('请输入模型名称。')
    with _lock:
        all_=get_secret('models',{'active':'qwen','profiles':{}})
        all_['active']=current['provider'];all_['profiles'][current['provider']]={k:v for k,v in current.items() if k not in ['provider','has_api_key']}
        set_secret('models',all_)
    return settings()
