"""Run only after stopping every Asset Manager instance."""
import argparse, os
from pathlib import Path
from app.config import Config
from app.maintenance import restore_offline

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('backup',type=Path)
    p.add_argument('--offline-confirmed',action='store_true',required=True,help='Confirm all application instances are stopped')
    args=p.parse_args()
    cfg=Config(os.getenv('CAM_DATA_DIR') or Path(__file__).parent/'data')
    safety=restore_offline(cfg,args.backup)
    print('Catalog restored. Pre-restore backup:',safety)
    print('Model files, settings and credentials were not restored. Inspect the library and queue before retrying jobs.')
