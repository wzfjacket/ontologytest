import os
from pathlib import Path
import uvicorn
from config import PORT,STATE_DIR

if __name__=='__main__':
    os.chdir(Path(__file__).resolve().parent)
    (STATE_DIR/'server.pid').write_text(str(os.getpid()),encoding='ascii')
    uvicorn.run('server:app',host='127.0.0.1',port=PORT,log_level='warning',access_log=False)
