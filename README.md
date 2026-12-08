# AI Asset Manager — 0.1.0
Phase 1 foundation; see spec.md for the original requirements.

## Windows quick start
Install Python 3.11 or 3.12 from python.org, including the Python launcher. Extract this ZIP to a writable folder. Double-click start.bat, then open http://127.0.0.1:8000 in your browser. Keep the terminal open; Ctrl+C stops the server. First run installs dependencies from PyPI. If dependency installation fails, delete the incomplete .venv and rerun.

Alternatively: `py -3 -m venv .venv`, `.venv\Scripts\python.exe -m pip install -r requirements.txt`, `.venv\Scripts\python.exe main.py`.

Data is stored in data/ by default; set CAM_DATA_DIR to an absolute writable directory before launching to change it. Port changes require restart. Settings are persisted in config/settings.json under that data directory. The app does not create or modify Forge directories, download models, or touch photos.db in this build.

## Implemented
Local FastAPI server, dark browser UI, dashboard, settings and mapping editing, path existence/creatability advisory, read-only category/library/job views, initial schema migration with foreign keys and indexes. Import and review, logs, and download engine are not yet implemented. No credentials are collected yet. The app does not verify Forge compatibility or contact Civitai.red.

## Tests
Install requirements-dev.txt and run `python -m pytest -q` in the project directory. The two initial tests cover API, persistence/validation, database initialization and migration idempotence. Tested in Linux container only, not Windows or browser automation. Creatability is advisory and does not guarantee permissions on Windows network drives.

## Next phase
Verify authorized Civitai.red interface and implement the provider adapter. Confirm exact Forge Classic Neo revision and test nested directories and JSON/WebP sidecars before enabling installation. Implement credential storage with Windows Credential Manager, not JSON settings.
