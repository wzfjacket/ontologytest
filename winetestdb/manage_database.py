"""Import or verify this dataset using the local mysql client.
Credentials: existing mysql login configuration or process-local MYSQL_PWD.
This script never stores credentials or changes account permissions.
"""
from pathlib import Path
import subprocess, json, sys, argparse, datetime

HERE=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument('action',choices=['import','validate'])
p.add_argument('--mysql',default=r'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe')
p.add_argument('--user',default='root')
p.add_argument('--host',default='127.0.0.1')
p.add_argument('--port',type=int,default=3306)
a=p.parse_args()
cmd=[a.mysql,'--protocol=TCP','--host='+a.host,'--port='+str(a.port),'--user='+a.user,'--connect-timeout=5','--default-character-set=utf8mb4','--batch','--raw','--skip-column-names']
def run(sql):
    r=subprocess.run(cmd,input=sql,encoding='utf-8',capture_output=True)
    if r.returncode:raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()
if a.action=='import':
    existing=run("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='winetestdb';")
    if existing:raise RuntimeError('winetestdb already exists; refusing to overwrite or append. Inspect it manually.')
    run((HERE/'winetestdb_full.sql').read_text(encoding='utf-8'))
    print('Database imported. Running verification...')

manifest=json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
tests=json.loads((HERE/'test_cases.json').read_text(encoding='utf-8'))
results=[]
def check(name,actual,expected):
    if actual!=expected:raise AssertionError(f'{name}: actual={actual!r}, expected={expected!r}')
    results.append({'check':name,'passed':True,'value':actual})
for t,info in manifest['tables'].items():
    check(t+' row count',int(run(f'SELECT COUNT(*) FROM winetestdb.`{t}`;')),info['rows'])
check('base table count',int(run("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='winetestdb' AND TABLE_TYPE='BASE TABLE';")),11)
check('view count',int(run("SELECT COUNT(*) FROM information_schema.VIEWS WHERE TABLE_SCHEMA='winetestdb';")),3)
for t in tests:
    text=run('USE winetestdb; '+t['sql']+';')
    check(t['name'],[int(x) for x in text.splitlines()] if text else [],t['expected_ids'])
checks={
 'blend percentages total 100':"SELECT COUNT(*) FROM (SELECT wine_id FROM wine_grapes GROUP BY wine_id HAVING SUM(blend_percent)<>100) x",
 'all complete wines have grapes':"SELECT COUNT(*) FROM wines w WHERE w.data_status='complete' AND NOT EXISTS(SELECT 1 FROM wine_grapes g WHERE g.wine_id=w.id)",
 'all complete wines have direct regions':"SELECT COUNT(*) FROM wines w WHERE w.data_status='complete' AND NOT EXISTS(SELECT 1 FROM wine_regions r WHERE r.wine_id=w.id)",
 'all complete wines have pairings':"SELECT COUNT(*) FROM wines w WHERE w.data_status='complete' AND NOT EXISTS(SELECT 1 FROM wine_food_pairings f WHERE f.wine_id=w.id)",
 'no missing grape references':"SELECT COUNT(*) FROM wine_grapes x LEFT JOIN wines w ON w.id=x.wine_id LEFT JOIN grape_varieties g ON g.id=x.grape_id WHERE w.id IS NULL OR g.id IS NULL",
 'no missing food references':"SELECT COUNT(*) FROM wine_food_pairings x LEFT JOIN wines w ON w.id=x.wine_id LEFT JOIN foods f ON f.id=x.food_id WHERE w.id IS NULL OR f.id IS NULL",
 'no missing region references':"SELECT COUNT(*) FROM wine_regions x LEFT JOIN wines w ON w.id=x.wine_id LEFT JOIN regions r ON r.id=x.region_id WHERE w.id IS NULL OR r.id IS NULL",
 'all wine makers resolve':"SELECT COUNT(*) FROM wines w LEFT JOIN wineries p ON p.id=w.winery_id WHERE w.winery_id IS NOT NULL AND p.id IS NULL",
 'unknown sample still has no invented facts':"SELECT COUNT(*) FROM wines WHERE id=5 AND (wine_name IS NOT NULL OR winery_id IS NOT NULL OR color_code IS NOT NULL OR body_code IS NOT NULL OR sugar_code IS NOT NULL OR vintage_year IS NOT NULL OR alcohol_percent IS NOT NULL)",
}
for name,sql in checks.items():check(name,int(run('USE winetestdb; '+sql+';')),0)
check('Chinese text round trip',run('SELECT wine_name FROM winetestdb.wines WHERE id=1;'),'学习酒庄示例红酒2022')
check('original demo regions resolve to France',run('SELECT GROUP_CONCAT(wine_id ORDER BY wine_id) FROM winetestdb.v_wine_regions_resolved WHERE region_id=1 AND wine_id<=5;'),'1,2,3')
check('original Napa resolves to United States',run('SELECT COUNT(*) FROM winetestdb.v_wine_regions_resolved WHERE wine_id=4 AND region_id=4;'),'1')
# All 26 original individual IRIs must be present exactly once in the entity tables.
originals=[]
for t in ['wine_colors','wine_bodies','wine_sugars','regions','wineries','grape_varieties','foods','wines']:
    originals.extend(run(f"SELECT ontology_iri FROM winetestdb.`{t}` WHERE ontology_iri LIKE 'https://example.org/wine-learning#%';").splitlines())
check('preserved original named individuals',len(originals),26)
check('original identities remain unique',len(set(originals)),26)
report={'database':'winetestdb','verified_at':datetime.datetime.now().astimezone().isoformat(),'server_version':run('SELECT VERSION();'),'connection':{'host':a.host,'port':a.port},'passed':True,'checks':results,'total_rows':manifest['total_rows'],'scope':'SQL data integrity and query baselines only; no agent or OWL-to-database runtime integration has been implemented.'}
(HERE/'validation_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
manifest['import_status']='imported_and_verified';manifest['verified_at']=report['verified_at']
(HERE/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'database':'winetestdb','passed':True,'checks':len(results),'total_rows':manifest['total_rows'],'query_counts':{t['name']:len(t['expected_ids']) for t in tests}},ensure_ascii=False,indent=2))
