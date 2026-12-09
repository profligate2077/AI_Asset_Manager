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

## v0.4.0 — Verified download staging (previous release)

Stop the server and back up `data` before extracting over the previous release. No new dependencies. Schema v3 adds persistent per-file staging jobs; a v2 database is automatically backed up before migration. Use only one running instance per data directory.

1. Import a supported Civitai.com model; explicitly select versions/files.
2. Generate and review JSON, then approve the batch. Click **Queue downloads**.
3. The worker re-fetches source metadata, verifies model/version/file identity and the approved SHA256, and uses the exact provider-issued file download link. Ambiguous URLs or missing hashes are rejected rather than guessing. Re-retrieve metadata and regenerate/approve if a source file has changed.
4. Download Queue shows per-file state, byte counts, progress, speed and estimated remaining time when available. The Settings concurrency value controls worker slots. Pause, resume, cancel, retry and retry-failed are available; partial files remain on disk after cancellation. Interrupted running jobs become paused at startup. Resume them manually.
5. Completed downloads are SHA256-verified and stored in `data/downloads/temporary/<job-id>.verified`. They are not installed or registered as installed models. Duplicate checks rehash existing staged or cataloged installed files before reuse. Concurrent identical downloads may both transfer before one is discarded. Unmanaged Forge files are not scanned yet.

The download engine uses HTTPS only and restricts redirects to the Civitai download endpoint and known storage host patterns; bearer credentials are not forwarded to storage hosts. Signed URLs are not persisted or shown in queue errors. Unknown storage hosts and authorization errors fail closed; .red is still disabled. Supports bounded retries for transient failures and HTTP Range continuation, with full SHA256 verification before staging. Retry delay is fixed by server Retry-After where supported, or bounded backoff; very long delays require manual retry. Preview retrieval, JSON/WebP disk generation, final installation, independent catalog registration, comprehensive logging/export and unmanaged duplicate scanning remain pending. Only simulated HTTP tests have been performed, not authenticated live downloads or Windows browser tests. Queue history is retained; the UI lists the most recent 200 jobs and 500 events. Use Refresh if progress polling pauses while a control is focused. No automatic staging cleanup yet; keep enough free disk space. Do not move verified files manually if you intend to use them in the next release.

Source reference: https://github.com/civitai/civitai-developer-docs/blob/main/site/reference/models.md and https://github.com/civitai/civitai/issues/2113 (reported storage redirects; not a contractual host list).

## v0.4.1 — Civitai.red hotfix (current release)
Both metadata hosts are enabled based on the successful user-provided .red API test. Existing credential storage is unchanged. Settings includes a model URL connection test. Red imports are revalidated against .red before downloading; provider-issued .com or .red download links are accepted. Credentials remain restricted to the two exact API hosts. Live file transfer is not yet verified; mock tests cover the cross-domain workflow. No schema or dependency changes. Earlier release notes are historical.

## v0.5.0 — Preview processing and guarded installation

Upgrade with the server stopped, backing up the entire data directory (including verified downloads). Extract over the existing source and run `.venv\Scripts\python.exe -m pip install -r requirements.txt` before starting. Pillow is a new dependency. No schema migration is needed.

In Download Queue, click **prepare** on a staged job. The worker rehashes the existing verified file, fetches the version's current image gallery in source order, generates WebP and approved JSON, and shows the preview and approved destination. No model redownload is required. After compatibility testing, click **install** and explicitly confirm. Test only with a disposable model root until the exact Forge revision's nested folder discovery, JSON and animated WebP support are confirmed. Changing the root after approval invalidates the old destination: regenerate and approve for the new root, and use a new job as needed. The installed file and sidecars share a basename, and successful installation registers the catalog. Existing destinations are never overwritten.

Limits: 50 images, 25 MiB per image, 40 million input pixels per image and 50 million output pixels per animation. Only recognized Civitai image hosts are allowed. Single-image or identical frames may encode as static/merged WebP. Gallery selection/reordering and pre-download thumbnails are deferred. Duplicate-skipped jobs cannot be prepared in this version. Preview retrieval uses current source gallery rather than a frozen approved image set. Media failures retain staged inputs and may be retried. Installation failures roll back newly created outputs on ordinary exceptions; a hard interruption may leave partial files that must be inspected manually before retry. Original inputs are removed after successful installation on a best-effort basis. Do not run multiple app instances against one data directory. Tests use simulated HTTP and a disposable Linux directory, not the installed Windows Forge build. Full library maintenance remains deferred.

## v0.5.1 — Preview CDN hotfix
Allow the documented `imagecache.civitai.com` HTTPS image host and report blocked hostnames without signed URLs. Existing verified downloads and database are unchanged. Retry media preparation on the existing job.

## v0.5.2 — Blob preview host hotfix
Allow the exact HTTPS hostname `blobs-b2.civitai.com` for preview images, as identified by the user's failed media job. Existing redirect checks, image validation and credential isolation remain unchanged. Retry Prepare on the existing job; no database migration or new dependencies are needed. Live CDN access has not been tested here.

## v0.6.0 — Model library

Upgrade by stopping the server, backing up `data`, and replacing source files. No new dependencies or database migration. Model Library supports animated WebP cards, grid/list views, thumbnail sizing, search/filter/sort, per-file details, hash verification, Windows Explorer, JSON editing with backups, read-only directory scanning, explicit registration of local files, and JSON/CSV export. Registration never moves or modifies model files and refuses known duplicate hashes. Scanning checks common model extensions; it is not a complete Forge type validator. Creator and tags for older imports can be recovered from existing metadata descriptions. WebP regeneration, moved-file relinking, preferred version selection, and full duplicate scanning remain future work. Keep a backup before editing metadata; filesystem/SQLite updates are not power-loss atomic. Windows/browser testing remains necessary.

## v0.6.1 — Queue feedback, installation efficiency, recoverable deletion
- The queue reports individual media and installation stages, using measured bytes/frame counts when available and indeterminate progress during encoding, flushing and database registration. Progress within a stage is transient, while job state remains persisted.
- Installation hashes the source while copying instead of reading it once separately. Exclusive file creation, disk flush and independent destination SHA256 verification are retained. Copying and final hashing still take time on large files; speedup depends on storage.
- From a gallery item's details, Delete model requires confirmation and moves the selected file and its matching JSON/WebP to `data/trash/<id>-<uuid>/assets/`, outside the Forge root. A manifest records the original paths. Other versions are not removed. Shared basenames are blocked. The catalog file record is removed; source and job history remain. Recover manually by copying assets back and registering/reimporting; no restore or permanent purge UI yet. Recovery storage occupies disk space; cross-volume moves can take time. Sudden shutdown during removal may require manual recovery using the manifest. Reimporting a deleted remote model requires a fresh approved workspace revision.
- No new dependencies or database migrations. Windows and browser performance need local validation.

## v0.6.2 — Collection-assisted batch import
Public collection metadata lookup on the URL's own host is available, but the documented API does not enumerate collection members. Paste model links from a collection you can access, one per line, into the new collection panel; links are canonicalized and deduplicated, then added to the ordinary import batch. The lookup is optional and does not prove membership. No undocumented endpoint, page scraping, or credentials are used for collection metadata. Keep batches and the persistent review workspace within 100 models. In Import Review, explicitly select latest published versions for unselected models, optionally filtering by exact base model; only source-designated primary files are preselected. Existing selections remain unchanged. Review and approve before queueing. No new dependencies or migration. Live collection lookup and browser interactions require local testing.

## v0.6.3 — Rendered collection HTML import

Enter the collection URL, then choose a saved rendered HTML or text file from your browser. Select discovered links, click Use selected links, then Add links to import batch. Validate and retrieve as usual. Collection metadata lookup uses the existing API key if configured. The parser reads anchors only, does not execute scripts or save HTML, strips slugs and rejects unsupported query parameters. Review discovered links: snapshots may be incomplete or include unrelated model links. For more than 100 entries, select smaller groups and finish each batch before starting another. No browser cookies, automatic authenticated browsing, pagination, provenance or installed-version filtering are implemented. No schema or dependency changes.

## v0.7.0 — Phase 7: backup, recovery and batch workflow

- Settings → Create catalog backup uses SQLite's online backup API and validates schema, integrity and foreign keys. The resulting `data/backups/catalog-*.db` includes the catalog, review workspace and queue history, not model weights, sidecars, temporary downloads, trash, settings or credentials. Copy the backup off the drive for disaster recovery.
- To restore, stop **every** Asset Manager instance (and do not start it again until restoration finishes). In PowerShell from the application directory, run:

  ```powershell
  .\.venv\Scripts\python.exe restore_catalog.py "data\backups\catalog-REPLACE-WITH-ACTUAL-NAME.db" --offline-confirmed
  ```

  The tool validates the backup and makes a pre-restore catalog backup. It refuses databases with unexpected schema versions or existing SQLite journal files. The offline flag is an explicit user assertion, not a process detector. After restoration, inspect library paths and queue records before retrying jobs; filesystem contents are not rolled back with the catalog. For a full workspace backup, stop the app and copy `data` and the Forge model tree separately; credentials are held separately in Windows Credential Manager. Never replace photos.db.
- Download Queue → Prepare all staged queues only successfully verified staged downloads. Install all ready requires explicit confirmation of compatibility and queues only media-ready jobs. Both respect existing concurrency and collision checks. Failed jobs are excluded and can be retried individually.
- Restart recovery: interrupted downloads become paused and may resume; media jobs become media_failed and retain verified source data; installation jobs become install_failed. Inspect the approved destination and move any confirmed partial files to a safe recovery folder before retrying; never remove existing unrelated assets. No automatic partial-file deletion is performed. The installed model and sidecars must have matching basenames.
- Windows/Forge compatibility: user confirmed nested LoRA discovery, JSON display, animated WebP and successful generation in their Forge Classic Neo build. Other model types and Windows backup/restore need local validation. Automated tests simulate network responses and use temporary filesystem roots.
- Collection import remains unchanged from v0.6.3. Automatic collection retrieval, preview selection/reordering, preferred versions, preview regeneration, trash restore UI, moved-file recovery and unattended pipeline execution remain deferred.
