import asyncio,contextlib,logging
from typing import Any
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from mcp.server import MCPServer
from config import APP_DIR,BASE_URL,PORT,settings,save_settings
from semantic import service
import providers
from agent import run_agent

mcp=MCPServer('Wine Ontology','葡萄酒本体与数据工具',instructions='通过OWLAPI/HermiT和本地MySQL提供只读葡萄酒查询。')

@mcp.tool()
async def get_business_context(terms:list[str]|None=None)->dict:
    """查询酒类业务词对应的实际OWL定义、属性、实体标识和数据库字段。数据查询前先调用。terms示例：["法国","饱满","学习酒庄"]。"""
    return await asyncio.to_thread(service.context,terms)

@mcp.tool()
async def query_wines(expression:str='Wine',filters:list[dict[str,Any]]|None=None,order_by:str='id',order:str='asc',limit:int=50,offset:int=0)->dict:
    """实际执行OWL/HermiT查询，再读取同一MySQL快照。expression是Manchester类表达式，如FrenchWine and FullBodiedRedWine。filters为[{field,operator,value}]，支持价格retail_price_cny、库存stock_bottles、年份vintage_year、酒精度alcohol_percent、名称wine_name、酒庄winery_name、data_status；operator为eq/ne/lt/lte/gt/gte/contains/is_null。limit 1-100。total是总数，rows是当前页。"""
    return await asyncio.to_thread(service.query,expression,filters,order_by,order,limit,offset)

@mcp.tool()
async def explain_result(query_id:str,wine_id:int)->dict:
    """查看某次查询已返回酒款的事实证据、产区路径、葡萄配比和搭配。需要query_wines返回的query_id和酒款id。"""
    return await asyncio.to_thread(service.explain,query_id,wine_id)

mcp_app=mcp.streamable_http_app(json_response=True,stateless_http=True)

@contextlib.asynccontextmanager
async def lifespan(app):
    async with mcp_app.router.lifespan_context(mcp_app):
        async def warm():
            try:await asyncio.to_thread(service.context,[])
            except Exception as exc:service.last_status={'ok':False,'message':str(exc)}
        task=asyncio.create_task(warm())
        yield
        task.cancel();service.bridge.close()

app=FastAPI(title='Wine Ontology Agent',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

@app.middleware('http')
async def local_boundary(request:Request,call_next):
    host=request.headers.get('host','').split(':')[0]
    if host not in ['127.0.0.1','localhost','testserver']:return JSONResponse({'detail':'仅允许本机访问。'},status_code=403)
    origin=request.headers.get('origin')
    if origin and origin not in [BASE_URL,f'http://localhost:{PORT}']:return JSONResponse({'detail':'请求来源不被允许。'},status_code=403)
    if request.url.path.startswith('/api/') and request.method=='POST' and request.headers.get('x-wine-agent')!='1':return JSONResponse({'detail':'缺少本地请求标记。'},status_code=403)
    if int(request.headers.get('content-length','0'))>1000000:return JSONResponse({'detail':'请求过大。'},status_code=413)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer';response.headers['X-Frame-Options']='DENY'
    return response

@app.exception_handler(ValueError)
async def value_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=400)
@app.exception_handler(RuntimeError)
async def runtime_error(request,exc):return JSONResponse({'detail':str(exc)},status_code=503)
@app.exception_handler(Exception)
async def unknown_error(request,exc):
    logging.error('Request failed: %s',type(exc).__name__)
    return JSONResponse({'detail':'服务执行失败。请检查数据库/推理服务状态，或查看本地服务日志。'},status_code=500)

@app.get('/')
async def index():return FileResponse(APP_DIR/'static/index.html')
@app.get('/api/status')
async def status():
    state=await asyncio.to_thread(service.status);conf=settings()
    return {**state,'model':{'configured':bool(conf['has_api_key'] or conf['provider']=='custom'),'provider':conf['provider'],'model':conf['model']},'url':BASE_URL,'mcp_url':BASE_URL+'/mcp'}
@app.get('/api/config')
async def config_get(provider:str|None=None):return settings({'provider':provider} if provider else None)
@app.post('/api/config')
async def config_save(payload:dict):return save_settings(payload)
@app.post('/api/models')
async def models(payload:dict):return await providers.list_models(settings(payload,include_key=True))
@app.post('/api/model/test')
async def test_model(payload:dict):return await providers.test_connection(settings(payload,include_key=True))
@app.get('/api/ontology')
async def ontology():return await asyncio.to_thread(service.context,[])

DEMOS={
 'french_full_red':{'expression':'FrenchWine and FullBodiedRedWine','title':'法国的饱满酒体红葡萄酒'},
 'red_wines':{'expression':'RedWine','title':'红葡萄酒'},
 'learning_winery':{'expression':'Wine and (hasMaker value LearningWinery)','title':'学习酒庄生产的酒款'},
 'seafood':{'expression':'SeafoodPairedWine','title':'已记录海鲜搭配的酒款'},
 'incomplete':{'expression':'Wine','filters':[{'field':'data_status','operator':'eq','value':'incomplete'}],'title':'资料不全的酒款'},
}

async def run_demo(name):
    if name not in DEMOS:raise ValueError('请选择一个预设示例；自由提问需要先配置模型。')
    preset=DEMOS[name];result=await query_wines(expression=preset['expression'],filters=preset.get('filters'),limit=50)
    return {**result,'answer':f'示例验证：{preset["title"]}共 {result["total"]} 款，当前显示 {result["returned"]} 款。本次实际执行了 HermiT 本体推理和 MySQL 查询，没有调用大模型。','model':'本地本体查询（无需模型）','mode':'demo'}

@app.post('/api/query')
async def demo(payload:dict):return await run_demo(payload.get('demo',''))

class ChatRequest(BaseModel):
    message:str=Field(min_length=1,max_length=6000)
    history:list[dict]=Field(default_factory=list,max_length=30)
    mode:str='agent'

chat_slots=asyncio.Semaphore(3)
@app.post('/api/chat')
async def chat(payload:ChatRequest):
    if payload.mode=='demo':
        raise ValueError('无需 Key 模式只执行页面上的固定示例。自由提问请先配置模型，避免忽略你的额外条件。')
    if payload.mode!='agent':raise ValueError('未知查询模式。')
    async with chat_slots:return await run_agent(payload.message,payload.history)

app.mount('/assets',StaticFiles(directory=APP_DIR/'static',check_dir=False),name='assets')
app.mount('/',mcp_app)
