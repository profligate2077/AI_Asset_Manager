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

## v0.2.0 — source integration

Upgrade by stopping the old server, backing up your `data` directory, and extracting over the previous source directory (or copying your existing `data` into the new directory). Run `.venv\Scripts\python.exe -m pip install -r requirements.txt` if the existing virtual environment was created for v0.1.0, then launch `start.bat`.

Import Models accepts HTTPS Civitai model URLs or numeric .com IDs, including optional `modelVersionId`, and text files (100 entries maximum). Validate then retrieve metadata. Only the documented https://civitai.com/api/v1/models/{id} endpoint is enabled. .red is recognized but blocked until its authorized interface is confirmed; no cross-domain fallback. Unknown query parameters are rejected to avoid retaining credentials. Requests are sequential; rate-limit errors stop the batch. Import Review allows explicit multi-version and file selection, preselecting source primary files. Metadata and selections are held in browser memory only, not installed or registered. Preview counts and dimensions are normalized, but image URLs, gallery display, and complete preview retrieval are deferred. No file download is enabled.

Optional .com credentials can be saved in Windows Credential Manager via Settings; CAM_CIVITAI_TOKEN overrides the stored credential for local testing. No plaintext settings storage. API integration is tested with mocked HTTP responses, not a live account. Windows vault and Forge behavior require local testing. Source docs: https://github.com/civitai/civitai-developer-docs/blob/main/site/index.md and https://github.com/orgs/civitai/discussions/2198.

## v0.3.0 — Persistent import review

Stop the server, back up `data`, and extract this release over the previous source. The schema migrates from v1 to v2, with an automatic database backup. No new dependencies. Start with `start.bat`.

Import models using the supported .com interface, choose versions/files, optionally override categories, and click Generate / refresh metadata. Edit the JSON for each selected file; the generated baseline is retained. Reset restores the baseline. Approve batch validates the saved JSON and generated destinations. Any subsequent draft save revokes approval. No files are downloaded or installed in this release. The active workspace is saved in SQLite and restored on restart; use Remove model to clear individual entries. Category additions and substring rules (create/enable/disable) are supported. Base-model mappings are configurable in Settings. Unknown base models are blank. Destination previews always use version folders and model/file IDs; this is provisional until Forge compatibility is tested. Existing files are not inspected by destination previews. Multiple independent batch history, category rename/delete, full rule editing UI, preview gallery, and live .red retrieval remain pending. Do not treat draft approval as authorization for any future downloader without server-side validation of provider data.
