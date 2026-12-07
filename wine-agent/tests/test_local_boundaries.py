import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from config import BASE_URL
from database import connect

class LocalServiceTests(unittest.TestCase):
    def test_configuration_is_redacted(self):
        for provider in ['qwen','deepseek','custom']:
            r=httpx.get(BASE_URL+'/api/config',params={'provider':provider},timeout=15);self.assertEqual(r.status_code,200)
            self.assertNotIn('api_key',r.json());self.assertIn('has_api_key',r.json())
    def test_cross_origin_and_missing_marker_rejected(self):
        for headers in [{},{'X-Wine-Agent':'1','Origin':'https://unrelated.example'}]:
            r=httpx.post(BASE_URL+'/api/query',json={'demo':'red_wines'},headers=headers,timeout=15);self.assertEqual(r.status_code,403)
    def test_demo_does_not_drop_extra_conditions(self):
        r=httpx.post(BASE_URL+'/api/chat',json={'message':'法国饱满红酒低于一元','mode':'demo'},headers={'X-Wine-Agent':'1'},timeout=15)
        self.assertEqual(r.status_code,400);self.assertIn('固定示例',r.json()['detail'])
    def test_demo_real_result_and_provenance(self):
        r=httpx.post(BASE_URL+'/api/query',json={'demo':'learning_winery'},headers={'X-Wine-Agent':'1'},timeout=150)
        self.assertEqual(r.status_code,200,r.text);data=r.json()
        self.assertEqual(data['total'],2);self.assertEqual([x['id'] for x in data['rows']],[1,2])
        self.assertIn('HermiT',json_string(data['trace']));self.assertEqual(len(data['evidence']['1']['region_paths'][0]),3)
    def test_read_only_account(self):
        with connect() as conn:
            with conn.cursor() as c:
                c.execute('SHOW GRANTS');grants=' '.join(str(x) for x in c.fetchall())
        self.assertIn('GRANT SELECT ON `winetestdb`.*',grants)
        for privilege in ['GRANT ALL','GRANT INSERT','GRANT UPDATE','GRANT DELETE']:
            self.assertNotIn(privilege,grants)

def json_string(x):
    import json
    return json.dumps(x,ensure_ascii=False)

if __name__=='__main__':unittest.main()
