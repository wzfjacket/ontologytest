import pymysql, hashlib, json
from decimal import Decimal
from config import get_secret

TABLES=['wine_colors','wine_bodies','wine_sugars','regions','wineries','grape_varieties','foods','wines','wine_grapes','wine_regions','wine_food_pairings']
CLASS_TABLES={'wine_colors':'WineColor','wine_bodies':'WineBody','wine_sugars':'WineSugar','regions':'Region','wineries':'Winery','grape_varieties':'GrapeVariety','foods':'Food','wines':'Wine'}
FIELD_META={
 'retail_price_cny':{'type':'number','unit':'人民币元','description':'模拟零售价；不在当前 OWL 中'},
 'stock_bottles':{'type':'integer','unit':'瓶','description':'模拟库存；不在当前 OWL 中'},
 'vintage_year':{'type':'integer','unit':'年','description':'对应 vintageYear'},
 'alcohol_percent':{'type':'number','unit':'%','description':'对应 alcoholPercent，13.5 表示 13.5%'},
 'bottle_ml':{'type':'integer','unit':'毫升','description':'瓶容量；不在当前 OWL 中'},
 'wine_name':{'type':'string','description':'对应 wineName'},
 'winery_name':{'type':'string','description':'hasMaker 对应酒庄的中文名称'},
 'entity_key':{'type':'string','description':'酒款英文标识'},
 'data_status':{'type':'string','description':'complete 或 incomplete；完整性是数据库口径'},
}

def jsonable(value):
    if isinstance(value,Decimal):return float(value)
    if isinstance(value,dict):return {k:jsonable(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [jsonable(v) for v in value]
    return value

def connect():
    conf=get_secret('database')
    if not conf:raise RuntimeError('数据库连接尚未初始化。')
    return pymysql.connect(**conf,charset='utf8mb4',cursorclass=pymysql.cursors.DictCursor,connect_timeout=5,read_timeout=30,write_timeout=15,autocommit=False)

def snapshot(conn):
    with conn.cursor() as c:
        c.execute('SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        c.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
        data={}
        for table in TABLES:
            c.execute('SELECT * FROM `'+table+'`');data[table]=c.fetchall()
    version=hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest()
    return data,version

def make_facts(data):
    facts=[]
    lookup={t:{x.get('id',x.get('code')):x['ontology_iri'] for x in data[t]} for t in CLASS_TABLES}
    def obj(s,p,o):
        if o is not None:facts.append({'kind':'object','subject':s,'property':p,'object':o})
    for t,cls in CLASS_TABLES.items():
        for row in data[t]:
            s=row['ontology_iri'];facts.append({'kind':'type','subject':s,'class':row['food_type'] if t=='foods' else cls})
    for w in data['wines']:
        s=w['ontology_iri']
        for p,col,target in [('hasMaker','winery_id','wineries'),('hasColor','color_code','wine_colors'),('hasBody','body_code','wine_bodies'),('hasSugar','sugar_code','wine_sugars')]:
            if w[col] is not None:obj(s,p,lookup[target][w[col]])
        for p,col,dt in [('wineName','wine_name','string'),('vintageYear','vintage_year','integer'),('alcoholPercent','alcohol_percent','decimal')]:
            if w[col] is not None:facts.append({'kind':'data','subject':s,'property':p,'value':str(w[col]),'datatype':dt})
    for row in data['regions']:
        if row['parent_region_id'] is not None:obj(row['ontology_iri'],'regionWithin',lookup['regions'][row['parent_region_id']])
    for t,p,target,col in [('wine_grapes','madeFromGrape','grape_varieties','grape_id'),('wine_regions','hasRegion','regions','region_id'),('wine_food_pairings','pairsWellWith','foods','food_id')]:
        for row in data[t]:obj(lookup['wines'][row['wine_id']],p,lookup[target][row[col]])
    return facts

def find_entities(data,terms):
    terms=[s.strip().casefold() for s in terms if s.strip()]
    results=[]
    for t,cls in CLASS_TABLES.items():
        for row in data[t]:
            text=' '.join(str(row.get(k) or '') for k in ['name_zh','wine_name','entity_key','code']).casefold()
            if any(term in text or (len(text)>1 and text in term) for term in terms):
                results.append({'class':row.get('food_type',cls),'name':row.get('entity_key',row.get('code')),'label':row.get('name_zh',row.get('wine_name')),'iri':row['ontology_iri']})
    return results[:60]

def select_wines(conn,ids,filters,order_by='id',order='asc',limit=50,offset=0):
    columns={k:('p.name_zh' if k=='winery_name' else 'w.'+k) for k in FIELD_META};columns['id']='w.id'
    if order_by not in columns:raise ValueError('不支持的排序字段。')
    if order not in ['asc','desc']:raise ValueError('排序方向只能是 asc 或 desc。')
    if not isinstance(limit,int) or not 1<=limit<=100:raise ValueError('每页数量必须为 1–100。')
    if not isinstance(offset,int) or offset<0 or offset>10000:raise ValueError('分页 offset 无效。')
    if len(filters)>12:raise ValueError('最多支持 12 个字段条件。')
    where=['w.id IN ('+','.join(['%s']*len(ids))+')'] if ids else ['1=0'];params=list(ids)
    ops={'eq':'=','ne':'<>','lt':'<','lte':'<=','gt':'>','gte':'>='}
    for f in filters:
        key=f.get('field');op=f.get('operator',f.get('op'));value=f.get('value')
        if key not in FIELD_META:raise ValueError('不支持的过滤字段：'+str(key))
        col=columns[key];typ=FIELD_META[key]['type']
        if op=='is_null':where.append(col+' IS NULL');continue
        if op not in ops and op!='contains':raise ValueError('不支持的过滤操作。')
        if typ in ['number','integer']:
            if isinstance(value,bool) or not isinstance(value,(int,float)):raise ValueError(key+' 必须使用数值。')
            import math
            if not math.isfinite(value):raise ValueError('数值必须有限。')
            if typ=='integer' and int(value)!=value:raise ValueError(key+' 必须使用整数。')
            if op=='contains':raise ValueError('数值字段不能使用 contains。')
        elif not isinstance(value,str) or len(value)>200:raise ValueError(key+' 必须使用不超过200字符的字符串。')
        if op=='contains':where.append('LOCATE(%s,'+col+') > 0');params.append(value)
        else:where.append(col+' '+ops[op]+' %s');params.append(value)
    common=' FROM wines w LEFT JOIN wineries p ON p.id=w.winery_id WHERE '+' AND '.join(where)
    select='SELECT w.id,w.entity_key,w.wine_name,p.name_zh AS winery_name,w.vintage_year,w.color_code,w.body_code,w.sugar_code,w.alcohol_percent,w.retail_price_cny,w.stock_bottles,w.data_status,w.ontology_iri'
    sql=select+common+' ORDER BY '+columns[order_by]+' '+order.upper()+',w.id ASC LIMIT %s OFFSET %s'
    with conn.cursor() as c:
        c.execute('SELECT COUNT(*) AS n'+common,params);total=c.fetchone()['n']
        c.execute(sql,params+[limit,offset]);rows=c.fetchall()
    return jsonable(rows),total,{'sql':sql,'parameters':params+[limit,offset]}

def row_evidence(data,rows):
    regions={r['id']:r for r in data['regions']};grapes={r['id']:r for r in data['grape_varieties']};foods={r['id']:r for r in data['foods']}
    out={}
    for wine in rows:
        wid=wine['id'];paths=[]
        for relation in data['wine_regions']:
            if relation['wine_id']!=wid:continue
            r=relation['region_id'];path=[];seen=set()
            while r is not None:
                if r in seen:raise ValueError('产区层级包含环，无法生成可靠路径。')
                seen.add(r);row=regions[r];path.append({'name':row['entity_key'],'label':row['name_zh'],'iri':row['ontology_iri']});r=row['parent_region_id']
            paths.append(path)
        out[str(wid)]={'wine_id':wid,'iri':wine['ontology_iri'],'asserted_values':{k:wine[k] for k in ['color_code','body_code','sugar_code']},'region_paths':paths,
          'grapes':[{'name':grapes[x['grape_id']]['name_zh'],'blend_percent':float(x['blend_percent'])} for x in data['wine_grapes'] if x['wine_id']==wid],
          'pairings':[{'name':foods[x['food_id']]['name_zh'],'type':foods[x['food_id']]['food_type']} for x in data['wine_food_pairings'] if x['wine_id']==wid]}
    return out
