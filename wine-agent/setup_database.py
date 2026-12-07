"""One-time local setup. Root password is read from environment or secure prompt."""
import os,getpass,secrets
import pymysql
from config import set_secret,get_secret

def main():
    if get_secret('database'):
        print('Database credential already configured; leaving it unchanged.');return
    password=os.environ.pop('WINE_SETUP_ROOT_PASSWORD',None) or getpass.getpass('MySQL root password: ')
    conn=pymysql.connect(host='127.0.0.1',user='root',password=password,charset='utf8mb4',autocommit=True)
    reader='wine_agent_reader';reader_password=secrets.token_urlsafe(32)
    try:
        with conn.cursor() as c:
            c.execute("SELECT COUNT(*) FROM mysql.user WHERE User=%s AND Host='localhost'",(reader,))
            if c.fetchone()[0]:reader+='_'+secrets.token_hex(3)
            c.execute('CREATE USER %s@%s IDENTIFIED BY %s',(reader,'localhost',reader_password))
            c.execute('GRANT SELECT ON winetestdb.* TO %s@%s',(reader,'localhost'))
        check=pymysql.connect(host='127.0.0.1',user=reader,password=reader_password,database='winetestdb')
        with check.cursor() as c:c.execute('SELECT COUNT(*) FROM wines');assert c.fetchone()[0]==500
        check.close()
        set_secret('database',{'host':'127.0.0.1','port':3306,'user':reader,'password':reader_password,'database':'winetestdb'})
        print('Read-only database account created and saved with Windows DPAPI protection.')
    finally:conn.close()

if __name__=='__main__':main()
