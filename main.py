import os
from pathlib import Path
import uvicorn
from app.main import create_app
from app.config import Config
if __name__=='__main__':
    root=os.getenv('CAM_DATA_DIR') or Path(__file__).parent/'data'
    uvicorn.run(create_app(root),host='127.0.0.1',port=Config(root).load().port)
