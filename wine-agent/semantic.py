import hashlib, json, os, queue, shutil, subprocess, threading, time, uuid
from collections import OrderedDict
from config import APP_DIR, STATE_DIR, ONTOLOGY_PATH
from database import connect,snapshot,make_facts,find_entities,select_wines,row_evidence,FIELD_META,jsonable,TABLES

class ReasonerBridge:
    def __init__(self):self.process=None;self.responses=queue.Queue();self.catalog=None;self.loaded_version=None;self.log=None
    def start(self):
        if self.process and self.process.poll() is None:return
        root=APP_DIR/'reasoner';main=root/'classes'/'WineReasonerBridge.class'
        if not main.exists():raise RuntimeError('本体推理组件尚未编译，请运行 reasoner/build.ps1。')
        java=shutil.which('java') or r'F:\develop\java17.0.20\bin\java.exe'
        cp=str(root/'classes')+';'+str(root/'lib'/'*')
        self.responses=queue.Queue();self.log=(STATE_DIR/'reasoner.log').open('a',encoding='utf-8')
        self.process=subprocess.Popen([java,'-Xmx1024m','-Dfile.encoding=UTF-8','-cp',cp,'WineReasonerBridge'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,encoding='utf-8',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),cwd=root)
        proc=self.process;responses=self.responses
        def read():
            for line in proc.stdout:
                try:responses.put(json.loads(line))
                except json.JSONDecodeError:continue
            responses.put({'ok':False,'error':{'message':'本体推理进程已退出，请检查本地日志。'}})
        threading.Thread(target=read,daemon=True).start();self.loaded_version=None
    def call(self,action,**kwargs):
        self.start();rid=uuid.uuid4().hex
        self.process.stdin.write(json.dumps({'id':rid,'action':action,**kwargs},ensure_ascii=False)+'\n');self.process.stdin.flush()
        try:r=self.responses.get(timeout=120)
        except queue.Empty:self.close();raise RuntimeError('本体推理超时；请缩小查询条件或检查模型一致性。') from None
        if not r.get('ok'):raise ValueError(r.get('error',{}).get('message','本体推理失败'))
        if r.get('id')!=rid:raise RuntimeError('本体推理响应不匹配。')
        return r['result']
    def load(self,data,version,path=ONTOLOGY_PATH):
        h=hashlib.sha256(path.read_bytes()).hexdigest();key=(str(path),h,version)
        if self.loaded_version!=key or not self.process or self.process.poll() is not None:
            result=self.call('load',ontology_path=str(path),facts=make_facts(data))
            if not result.get('consistent'):raise ValueError('当前本体与数据不一致，已停止查询。')
            self.catalog=result.get('catalog',result);self.loaded_version=key
        return self.catalog,h
    def close(self):
        if self.process:
            try:self.process.terminate();self.process.wait(timeout=5)
            except Exception:self.process.kill()
        self.process=None;self.loaded_version=None
        if self.log:self.log.close();self.log=None

class WineService:
    def __init__(self):
        self.bridge=ReasonerBridge();self.lock=threading.RLock();self.history=OrderedDict();self.last_status={'ok':False,'message':'正在准备本体服务'}
    def context(self,terms=None):
        terms=terms or []
        if not isinstance(terms,list) or len(terms)>20 or any(not isinstance(x,str) or len(x)>200 for x in terms):raise ValueError('terms 应为最多20个简短业务词。')
        with self.lock,connect() as conn:
            data,version=snapshot(conn);catalog,h=self.bridge.load(data,version)
            self.last_status={'ok':True,'classes':len(catalog.get('classes',[])),'hash':h,'snapshot':version}
            return {'ontology_hash':h,'data_snapshot':version,'classes':catalog.get('classes',[]),'object_properties':catalog.get('object_properties',[]),'data_properties':catalog.get('data_properties',[]),'entities':find_entities(data,terms),'database_fields':FIELD_META,
              'semantics':'类与关系定义来自实际 OWL。价格/库存为数据库扩展字段。NULL 是未知；未推出某类不等于属于其否定。FrenchWine 使用酒款产区，不使用酒庄所在地。',
              'query_help':'query_wines 支持 expression (Manchester 表达式)，如 FrenchWine and FullBodiedRedWine；实体关系如 Wine and (hasMaker value LearningWinery)。filters 数值参数需数值类型。'}
    def query(self,expression='Wine',filters=None,order_by='id',order='asc',limit=50,offset=0):
        if not isinstance(expression,str) or not 1<=len(expression)<=2000:raise ValueError('本体查询表达式长度应为1–2000字符。')
        filters=filters or [];started=time.perf_counter()
        with self.lock,connect() as conn:
            data,version=snapshot(conn);catalog,h=self.bridge.load(data,version)
            inferred=self.bridge.call('query',expression=expression)
            iri_to_id={w['ontology_iri']:w['id'] for w in data['wines']}
            ids=sorted({iri_to_id[x] for x in inferred.get('instances',[]) if x in iri_to_id})
            rows,total,sql=select_wines(conn,ids,filters,order_by,order,limit,offset)
            evidence=row_evidence(data,rows);qid=uuid.uuid4().hex[:16]
            trace=[{'step':'ontology','title':'读取实际 OWL 定义','details':{'file':ONTOLOGY_PATH.name,'sha256':h}},
                   {'step':'snapshot','title':'映射 MySQL 实例事实','details':{'snapshot':version,'wine_count':len(data['wines']),'facts':len(make_facts(data))}},
                   {'step':'reasoner','title':'HermiT 执行本体查询','details':{'expression':expression,'candidate_count':len(ids),'candidate_wine_ids':ids}},
                   {'step':'sql','title':'同一快照读取 MySQL 明细','details':{'total':total,'returned':len(rows),'filters':filters,**sql}}]
            out={'query_id':qid,'expression':expression,'rows':rows,'total':total,'returned':len(rows),'offset':offset,'limit':limit,'trace':trace,'evidence':evidence,'ontology_hash':h,'data_snapshot':version,'elapsed_ms':round((time.perf_counter()-started)*1000),'note':'模拟业务数据。只返回当前能够证明符合条件的实例，缺少事实不等于否定。'}
            self.history[qid]=out
            while len(self.history)>60:self.history.popitem(last=False)
            self.last_status={'ok':True,'classes':len(catalog.get('classes',[])),'hash':h,'snapshot':version}
            return out
    def explain(self,query_id,wine_id):
        with self.lock:
            result=self.history.get(query_id)
            if not result:raise ValueError('查询记录不存在或已过期，请重新查询。')
            proof=result['evidence'].get(str(wine_id))
            if not proof:raise ValueError('该酒款不在这次返回的记录中。')
            return {'query_id':query_id,'expression':result['expression'],'ontology_hash':result['ontology_hash'],'data_snapshot':result['data_snapshot'],'database_evidence':proof,'note':'这是查询快照中的事实和关联路径，不是大模型生成的推理过程。'}
    def status(self):
        try:
            with connect() as conn:
                with conn.cursor() as c:
                    counts={}
                    for t in TABLES:
                        c.execute('SELECT COUNT(*) AS n FROM `'+t+'`');counts[t]=c.fetchone()['n']
            db={'ok':True,'rows':counts['wines'],'tables':counts,'name':'winetestdb'}
        except Exception:db={'ok':False,'message':'无法连接本机 MySQL，请确认 MySQL80 服务已启动。'}
        return {'database':db,'ontology':self.last_status}

service=WineService()
