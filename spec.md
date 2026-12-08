# Civitai Asset Manager

## Software Requirements Specification

**Document version:** 1.0\
**Status:** Requirements baseline\
**Target platform:** Windows\
**Target WebUI:** Forge Classic (Neo branch)\
**Application type:** Localhost web application

------------------------------------------------------------------------

## 1. Purpose and scope

Civitai Asset Manager (CAM) is a local-first application for importing
model URLs from Civitai.red, reviewing model/version metadata,
downloading selected model files and preview images, generating
Forge-compatible JSON sidecars and animated WebP previews, organizing
assets into the user's Forge Classic model directories, and maintaining
a searchable local catalog.

The application is intended to replace a manual workflow involving model
downloads, copying preview images, and creating animated preview files.

The application must not depend on a remote hosted backend. It runs on
the user's Windows computer and accesses only configured local
directories. Website access must use an authorized and supported
interface, valid credentials where required, and applicable rate limits.
The implementation must not bypass authentication, access controls, or
anti-automation restrictions.

### 1.1 Goals

-   Import one or many Civitai.red model URLs.
-   Retrieve model, version, file, and preview metadata.
-   Allow explicit version and file selection.
-   Automatically classify models while allowing user corrections.
-   Generate and batch-review JSON sidecars.
-   Download selected model files and all preview images for selected
    versions.
-   Generate animated WebP sidecars at 416 × 608 and quality 50.
-   Organize files under the configured Forge model directory.
-   Detect duplicates using SHA256 and skip identical files.
-   Retain multiple versions without overwriting each other.
-   Maintain a separate SQLite catalog and recover from interrupted
    work.
-   Provide library search, maintenance, and backup features.

### 1.2 Out of scope for initial release

-   Hosting the application on the public internet.
-   Bypassing website restrictions or scraping protected pages.
-   Managing or modifying Forge itself.
-   Automatically deleting or replacing existing model files.
-   Downloading every file from every version without user selection.
-   Retaining original preview images permanently.

------------------------------------------------------------------------

## 2. User environment and configuration

### 2.1 Target installation

Default Forge installation:

`Z:\StableDiffusion\sd-webui-forge-classic`

Default model root:

`Z:\StableDiffusion\sd-webui-forge-classic\models`

The installation path must be configurable in application settings. CAM
must validate that the configured model root exists or can be created,
and must display a warning if the path is unavailable.

### 2.2 Model type destination mapping

The following mapping is authoritative for the initial installation:

  Normalized model type           Forge directory
  ------------------------------- --------------------------
  ControlNet                      `ControlNet`
  ControlNet Preprocessor         `ControlNetPreprocessor`
  Diffusers                       `diffusers`
  Textual Inversion / Embedding   `embeddings`
  Upscaler / ESRGAN               `ESRGAN`
  LoRA                            `Lora`
  Checkpoint                      `Stable-diffusion`
  Text Encoder                    `text_encoder`
  VAE                             `VAE`

Mappings must be configurable through a settings file and editable in
the UI. Unknown model types must be assigned to an `Uncategorized` or
configurable fallback destination; CAM must not silently invent a Forge
directory mapping.

### 2.3 Application data directory

Proposed application data layout:

``` text
civitai_asset_manager/
├── main.py
├── config/
│   ├── settings.json
│   ├── categories.json
│   └── model_type_mappings.json
├── database/
│   └── models.db
├── downloads/
│   └── temporary/
├── logs/
└── backups/
```

The application data directory must be configurable. API credentials
must not be stored in plain text in the general settings file or
exported metadata. Use an appropriate local secret store or protected
configuration mechanism.

### 2.4 Runtime and access

-   Backend: Python with FastAPI.
-   Frontend: browser-based local UI.
-   Database: SQLite in a separate `models.db`.
-   Default bind address: `127.0.0.1`.
-   Default port: configurable, initially 8000.
-   No LAN access by default.
-   Use background workers for downloads and media processing.
-   Communicate job status to the UI using polling or
    WebSockets/server-sent events.

------------------------------------------------------------------------

## 3. Source integration

### 3.1 Provider adapter

Civitai.red is the initial source. Website integration must be isolated
behind a provider interface so other supported sources can be added
later.

Before implementation, verify which authorized API or documented
interface Civitai.red supports. Do not assume that Civitai.com
endpoints, authentication, identifiers, response fields, or download
URLs are identical on Civitai.red.

The adapter must: - Parse supported model URLs and extract model ID and
optional version ID. - Retrieve model details, versions, files, tags,
creator, descriptions, base model, trigger words, and preview image URLs
where available. - Normalize source responses into internal data
structures. - Handle pagination, rate limits, transient failures, and
expired download URLs. - Store the original source URL and source
identifiers. - Avoid logging API secrets or signed download URLs
containing credentials.

If a field is unavailable from the supported source interface, leave it
unknown and allow manual editing. Do not fabricate metadata.

### 3.2 URL input methods

Initial requirements: - Paste one URL. - Paste multiple URLs, one per
line. - Import a `.txt` file containing URLs. - Detect repeated URLs and
repeated model IDs within an import batch. - Accept a model ID where
supported. - Preserve the original URL, including a selected
`modelVersionId` query parameter.

The UI should validate URLs and show unsupported or malformed entries
before creating jobs.

------------------------------------------------------------------------

## 4. Import and review workflow

The standard workflow is:

1.  Import URLs.
2.  Validate and deduplicate the input list.
3.  Retrieve model metadata.
4.  Select a version for each model.
5.  Select downloadable files.
6.  Determine model type and suggest category.
7.  Retrieve the selected version's preview image list.
8.  Generate JSON metadata for each selected model file.
9.  Review and approve all generated JSON documents as a batch.
10. Start downloads and media processing.
11. Verify and install assets.
12. Update the database and report results.

A model may be skipped or removed from the batch without blocking other
models.

### 4.1 Version selection

-   The user explicitly selects a version before downloading.
-   Do not silently select the latest version.
-   Show version name, date, base model, description, and other
    available source metadata.
-   Permit multiple versions of the same model to be selected in one
    batch.
-   Multiple versions must coexist without overwriting one another.

### 4.2 File selection

-   Preselect the source-designated primary file when the source
    identifies one.
-   Allow the user to select additional files.
-   Show filename, format, size, precision/variant, and source primary
    designation when available.
-   Allow the user to change which file is considered primary.
-   If the source does not identify a primary file, require user
    selection or apply a clearly explained fallback.
-   Each selected model file receives its own JSON and WebP sidecars.

### 4.3 Preview selection

-   Download all preview images associated with the selected version by
    default.
-   Preserve the source gallery order.
-   Permit individual images to be excluded or reordered before
    processing.
-   Preview images are temporary inputs; original images are not
    retained after successful WebP generation.
-   If WebP generation fails, retain staged originals until retry or
    explicit cleanup.

------------------------------------------------------------------------

## 5. Automatic categorization

### 5.1 Category model

Model type and organizational category are separate attributes.

Examples of categories: - Character - Style - Concept - Checkpoint -
Uncategorized

The category list must be editable and configurable. The initial
examples are not an exhaustive or immutable taxonomy.

### 5.2 Classification priority

Use the following priority: 1. Explicit category information supplied by
the source, if it maps reliably to the application's taxonomy. 2. Source
tags and model metadata. 3. Model/version description. 4. Model name. 5.
User-defined classification rules.

If confidence is insufficient, use `Uncategorized`.

### 5.3 Corrections and learning rules

-   Users can override an automatically assigned category during review
    or from the library.
-   The user may save a correction as a reusable classification rule.
-   Rules must be inspectable, editable, disableable, and ordered by
    priority.
-   A category correction must not change the source's original tags or
    model type.
-   Reclassification of existing records must require an explicit user
    action.

------------------------------------------------------------------------

## 6. Filesystem organization

### 6.1 Required hierarchy

The agreed hierarchy is:

**Forge model type directory → application category → model folder →
version-specific folder when needed**

Example:

``` text
models/
└── Lora/
    └── Character/
        └── Tinker_Bell/
            └── Version_1075382/
                ├── Tinker_Bell.safetensors
                ├── Tinker_Bell.json
                └── Tinker_Bell.webp
```

For a model with only one installed version, the implementation may omit
the version subfolder if doing so is safe and consistent. If multiple
versions are installed, version-specific folders or another
collision-safe naming strategy are required.

**Compatibility gate:** Before finalizing this hierarchy, verify that
the target Forge Classic Neo build discovers model files in nested
directories and recognizes sidecar JSON and animated WebP files in those
locations. If it does not, provide a compatible layout option. Do not
assume nested directory discovery or sidecar behavior without testing
against the target build.

### 6.2 Naming

-   JSON and WebP sidecars must have exactly the same basename as their
    corresponding model file.
-   Example: `Tinker_Bell.safetensors`, `Tinker_Bell.json`,
    `Tinker_Bell.webp`.
-   For a second file: `Tinker_Bell_fp32.safetensors`,
    `Tinker_Bell_fp32.json`, `Tinker_Bell_fp32.webp`.
-   Sanitize Windows-invalid filename characters.
-   Detect folder and filename collisions.
-   Use a stable source ID/version ID suffix or version folder when
    required.
-   Never silently overwrite an existing file.

### 6.3 Multiple versions

-   Multiple versions of one source model may coexist.
-   Installing a new version must not replace an older version.
-   The database must associate every local file with its exact source
    model, version, and selected file record.
-   The UI must distinguish installed versions and their file states.
-   The user can choose a preferred/default version in the library, but
    this must not delete other versions.

### 6.4 Model folder contents

For each selected model file: - Model file. - Matching `.json`
sidecar. - Matching animated `.webp` sidecar.

No original preview image files are retained after successful
processing. Temporary source images must be stored outside the final
model folder and removed only after successful WebP generation and
installation, subject to recovery rules.

### 6.5 Safe installation

-   Download to a temporary staging directory.
-   Verify file size and source hash where available.
-   Calculate SHA256 locally.
-   Generate and validate sidecars.
-   Move completed assets into the final destination only after all
    required steps succeed.
-   Use atomic/replace-safe operations where supported.
-   Never mark a model file installed until required assets have been
    successfully installed.
-   On failure, retain job state and enough staged data to retry.

------------------------------------------------------------------------

## 7. Duplicate detection

SHA256 is the authoritative content-identity check.

-   Calculate SHA256 for each completed download.
-   Compare against existing managed files in the database.
-   Skip downloading or installing a file when an identical hash is
    already present and its managed record is valid.
-   Check existing files in configured Forge directories when practical,
    including files not originally installed by CAM.
-   A matching filename alone is not sufficient to prove a duplicate.
-   If the same content is found at another path, report the existing
    path and allow the user to register or reuse it rather than creating
    another copy.
-   Record skipped duplicates in the job history.
-   Do not automatically delete duplicate files already on disk.

------------------------------------------------------------------------

## 8. JSON sidecar generation

### 8.1 Required schema

The initial sidecar format is:

``` json
{
    "description": "Model Version: ...\nArtist: ...\nType: ...\nTags: ...\nModel: ...\nVersion ID: ...\nLink: ...",
    "sd version": "xl",
    "activation text": "",
    "preferred weight": 0.8,
    "negative text": "",
    "notes": ""
}
```

Field names and data types must be preserved exactly for compatibility.

### 8.2 Field mapping

  -----------------------------------------------------------------------
  JSON field                          Source or behavior
  ----------------------------------- -----------------------------------
  `description`                       Generated summary containing
                                      version, creator, category/type,
                                      tags, model ID, version ID, and
                                      source URL

  `sd version`                        Normalized base model identifier

  `activation text`                   Source trigger words or activation
                                      text

  `preferred weight`                  Source recommendation if available;
                                      otherwise configured default,
                                      initially 0.8

  `negative text`                     Source negative prompt if
                                      available; otherwise empty string

  `notes`                             User-entered notes; otherwise empty
                                      string
  -----------------------------------------------------------------------

Do not invent trigger words, base models, creator names, or
recommendations. Unknown values must remain blank or be marked for
review.

The exact normalization mapping for `sd version` must be configurable
and tested against source base-model values. For example, Illustrious XL
should normalize to `xl` if that is the agreed Forge metadata
convention.

### 8.3 Batch review

-   Generate a JSON document for every selected model file.
-   Show all generated documents in one batch review interface.
-   Show model name, version, file name, category, and review status.
-   Permit editing each document.
-   Validate JSON syntax and expected field types.
-   Provide a reset-to-generated option.
-   Preserve user edits when source metadata is refreshed, unless the
    user explicitly chooses to regenerate/overwrite.
-   Support batch approval.
-   A model can be skipped without blocking the batch.
-   Downloads must not start until the batch is approved, except for an
    explicitly configured future unattended mode.

### 8.4 Per-file metadata

Every model file has its own JSON sidecar and database association.
Multiple files in one version may start with the same metadata values,
but editing one file's sidecar must not unintentionally overwrite
another file's metadata.

------------------------------------------------------------------------

## 9. Animated WebP generation

### 9.1 Defaults

  Setting         Default
  --------------- -------------------------------
  Format          Animated WebP
  Width           416 px
  Height          608 px
  Resize mode     Center crop
  Quality         50
  Encoding        Lossy
  Loop            Infinite
  Source images   All selected-version images
  Image order     Original source gallery order

### 9.2 Processing rules

-   Download all selected-version preview images to temporary storage.
-   Decode and validate each image.
-   Apply center crop to the target aspect ratio.
-   Resize to exactly 416 × 608.
-   Preserve source gallery order unless the user reorders images.
-   Encode frames into one animated WebP.
-   Preserve configured frame duration and infinite looping.
-   Validate the resulting WebP before installation.
-   Use a configurable frame duration; initial default: 1000 ms per
    frame.
-   Make quality, frame duration, dimensions, and loop behavior
    configurable.
-   Do not retain original images after successful WebP generation and
    installation.
-   Keep staged originals if processing fails so the operation can be
    retried.

### 9.3 Per-file output

Each selected model file gets a WebP with the same basename: -
`Tinker_Bell.safetensors` - `Tinker_Bell.json` - `Tinker_Bell.webp`

If one version contains multiple model files, each file gets its own
sidecar pair. The implementation may reuse the same generated animation
bytes where the selected preview set is identical, but must write
correctly named files and maintain separate database associations.

### 9.4 Image processing library

Select a maintained Python imaging/animation library during
implementation. Confirm that it supports animated WebP encoding, quality
control, frame durations, and looping on the target Windows environment.
Include tests for frame count, dimensions, duration, and loop metadata.

------------------------------------------------------------------------

## 10. Download manager and job processing

### 10.1 Queue

-   Support batches of 1--50 or more model URLs.
-   Provide configurable simultaneous downloads.
-   Show per-file and per-model progress, speed, and status.
-   Support pause, resume, cancel, retry, and retry-failed.
-   Resume interrupted downloads when the server supports HTTP range
    requests.
-   Handle rate limits and transient network errors with bounded retries
    and backoff.
-   Refresh expiring download URLs through the provider adapter when
    possible.
-   Do not repeat successful stages unnecessarily.

### 10.2 Job stages

Recommended stages: 1. `queued` 2. `fetching_metadata` 3.
`awaiting_version_selection` 4. `awaiting_file_selection` 5.
`classifying` 6. `generating_metadata` 7. `awaiting_json_review` 8.
`downloading_model` 9. `downloading_previews` 10. `processing_previews`
11. `verifying` 12. `installing` 13. `registering` 14. `completed` 15.
`skipped_duplicate` 16. `failed` 17. `cancelled`

The job model should support retrying an individual failed stage.

### 10.3 Progress and logs

-   Show overall batch progress.
-   Show each model's current stage.
-   Show file-level download progress.
-   Record errors with actionable explanations.
-   Avoid exposing API keys or signed URLs in logs.
-   Keep logs available for troubleshooting and export.

------------------------------------------------------------------------

## 11. Database design

Database file: `database/models.db`.

The database is separate from the user's existing `photos.db`. Initial
implementation must not modify `photos.db`.

### 11.1 Proposed tables

#### `models`

One record per source model. - `id` primary key - `source` -
`source_model_id` - `name` - `creator` - `model_type` - `category_id` -
`source_url` - `description` - `created_at` - `updated_at` -
`library_status`

Unique constraint: `(source, source_model_id)`.

#### `model_versions`

One record per source model version. - `id` primary key - `model_id`
foreign key - `source_version_id` - `version_name` - `base_model` -
`description` - `activation_text` - `preferred_weight` -
`published_at` - `source_metadata_json` - `download_status`

Unique constraint: `(model_id, source_version_id)`.

#### `model_files`

One record per source downloadable file/local installed file
association. - `id` primary key - `version_id` foreign key -
`source_file_id` - `filename` - `local_path` - `file_format` -
`file_size` - `sha256` - `is_primary` - `precision` -
`download_status` - `installed_at`

Where source file IDs are unavailable, use a stable internal identifier
and retain the source metadata needed to distinguish files.

#### `model_previews`

One record per source preview and generated preview association. - `id`
primary key - `model_id` foreign key - `version_id` foreign key -
`source_image_id` - `source_url` - `sort_order` - `selected` -
`temporary_path` - `processing_status` - `generated_webp_path` -
`width` - `height` - `frame_count`

Original image bytes are temporary and must not be retained after
successful processing.

#### `model_metadata`

One record per model file sidecar. - `id` primary key - `model_file_id`
foreign key - `metadata_json` - `generated_metadata_json` -
`is_approved` - `approved_at` - `updated_at`

Store the generated baseline separately from the user's edited version
so resets and refreshes are possible.

#### `categories`

-   `id` primary key
-   `name`
-   `description`
-   `is_active`
-   `sort_order`

#### `tags`

-   `id` primary key
-   `name`

#### `model_tags`

-   `model_id` foreign key
-   `tag_id` foreign key

Composite primary key: `(model_id, tag_id)`.

#### `classification_rules`

-   `id` primary key
-   `rule_name`
-   `match_field`
-   `match_type`
-   `match_value`
-   `category_id` foreign key
-   `priority`
-   `is_enabled`

#### `download_jobs`

-   `id` primary key
-   `batch_id`
-   `model_id` foreign key
-   `version_id` foreign key
-   `status`
-   `current_stage`
-   `progress`
-   `error_message`
-   `created_at`
-   `updated_at`
-   `completed_at`

#### `download_history`

-   `id` primary key
-   `job_id` foreign key
-   `event_type`
-   `message`
-   `created_at`

#### `settings`

-   `key` primary key
-   `value_json`
-   `updated_at`

### 11.2 Database requirements

-   Enable SQLite foreign keys.
-   Use transactions for related database updates.
-   Add indexes for source IDs, names, categories, tags, hashes, paths,
    and job status.
-   Use schema migrations from the first release.
-   Back up the database before migrations.
-   Provide backup and restore functions.
-   Never store model binary contents in SQLite.
-   Store paths and metadata, not large media blobs.

------------------------------------------------------------------------

## 12. User interface

### 12.1 Main navigation

Initial screens: 1. Dashboard 2. Import Models 3. Import Review 4.
Download Queue 5. Model Library 6. Categories and Rules 7. Settings 8.
Logs and History

### 12.2 Dashboard

Display: - Total managed models. - Installed model files. - Installed
versions. - Storage usage. - Pending downloads. - Failed jobs. - Missing
sidecars. - Missing files. - Recent activity.

### 12.3 Import screen

-   Large multiline URL input.
-   Text-file import.
-   URL validation.
-   Duplicate URL/model detection.
-   Batch creation.
-   Retrieval status.

### 12.4 Version and file selection

-   Model summary and creator.
-   Version list.
-   Version metadata.
-   File list with primary preselection.
-   Additional file selection.
-   Preview image gallery.
-   Automatic category suggestion and editable category.
-   Destination preview.

### 12.5 JSON review

-   Batch model/file list.
-   Per-file JSON editor.
-   Validation feedback.
-   Generated-versus-edited comparison.
-   Review status.
-   Batch approval.
-   Skip model action.

### 12.6 Download queue

-   Batch and individual progress.
-   Current processing stage.
-   Speed and remaining bytes when available.
-   Pause/resume/cancel/retry.
-   Failed-job explanations.
-   Filter by status.

### 12.7 Model library

Search and filter by: - Name - Creator - Model type - Category - Tags -
Base model - Version - Installed/missing status

Model detail page: - Source link. - Model and version information. -
Local file list. - JSON editor. - Animated WebP preview. - Trigger
words. - Preferred weight. - Tags and category. - File hashes and
sizes. - Open folder action. - Regenerate JSON/WebP action. - Locate
moved file action.

### 12.8 Settings

-   Forge installation path.
-   Model root.
-   Model type directory mappings.
-   Category list and classification rules.
-   Download concurrency and retry policy.
-   API credentials/configuration.
-   WebP dimensions, quality, crop, frame duration, loop.
-   Temporary storage location.
-   Database and backup location.
-   Host and port.

------------------------------------------------------------------------

## 13. Library maintenance

Initial maintenance operations: - Scan configured Forge directories. -
Detect files not registered in the database. - Detect database records
whose files are missing. - Detect missing JSON sidecars. - Detect
missing WebP sidecars. - Verify hashes. - Locate moved files. -
Regenerate JSON from stored metadata. - Regenerate WebP when source
preview images can be retrieved again. - Identify newer remote versions
where the source supports version lookup. - Export model catalog to JSON
or CSV. - Back up and restore `models.db`.

Since original previews are not retained, WebP regeneration may require
downloading the source preview images again. This limitation must be
made clear in the UI.

------------------------------------------------------------------------

## 14. Security and reliability

-   Bind to localhost by default.
-   Do not expose the application to LAN or public networks unless
    explicitly configured.
-   Keep credentials out of logs, sidecars, and exported metadata.
-   Validate source URLs and downloaded content.
-   Use safe filenames and prevent path traversal.
-   Restrict filesystem writes to configured model and application data
    roots.
-   Confirm destructive operations.
-   Do not overwrite existing files silently.
-   Handle disk-full conditions.
-   Handle process shutdown during downloads.
-   Recover or mark interrupted jobs on startup.
-   Retain diagnostic logs.
-   Never claim an install succeeded until filesystem verification and
    database registration are complete.

------------------------------------------------------------------------

## 15. Compatibility and implementation gates

The following must be tested against the exact installed Forge Classic
Neo revision before relying on them:

1.  Whether model discovery recurses into `Type/Category/Model/Version`
    subdirectories.
2.  Whether the WebUI recognizes model-specific `.json` sidecars in the
    proposed location.
3.  Whether animated `.webp` sidecars are displayed as model previews.
4.  Whether the JSON schema and exact field names match the installed
    Forge build.
5.  Whether model-type directory mappings work for all listed types.
6.  Whether `--model-ref` or another supported configuration can be used
    if a centralized model root is desirable.

If nested directory discovery is unsupported, the application must
provide a compatible storage mode, such as a flat Forge model directory
with a separate organized library/archive. Do not sacrifice WebUI
compatibility to preserve the preferred folder hierarchy.

Also verify Civitai.red's currently supported authorized
metadata/download interface, authentication behavior, rate limits, and
image URL behavior before implementing the provider adapter.

------------------------------------------------------------------------

## 16. Testing requirements

### Unit tests

-   URL parsing.
-   Source metadata normalization.
-   Model-type mapping.
-   Category classification.
-   Windows filename sanitization.
-   SHA256 duplicate detection.
-   JSON generation and validation.
-   Version/file association.
-   Database migrations.
-   Job state transitions.

### Integration tests

-   Retrieve a known model and version.
-   Select primary and optional files.
-   Generate and approve JSON.
-   Download a small test asset.
-   Download preview images.
-   Generate animated WebP at exactly 416 × 608.
-   Verify frame count, quality configuration, duration, and loop
    behavior.
-   Install sidecars with matching basenames.
-   Register records in SQLite.
-   Restart the application and recover job state.

### Compatibility tests

Use a disposable/test Forge model directory and the target Forge Classic
Neo revision. Verify model discovery, metadata reading, and animated
preview display before enabling the nested folder layout as the default.

### Acceptance criteria

A release candidate is acceptable when a user can: 1. Import multiple
supported Civitai.red URLs. 2. Select model versions and files. 3.
Review and approve generated JSON in a batch. 4. Download selected model
files and all selected-version previews. 5. Skip duplicate file content
using SHA256. 6. Generate matching 416 × 608 animated WebP sidecars at
quality 50. 7. Install assets into the configured
model-type/category/model structure, subject to verified Forge
compatibility. 8. Retain multiple versions without overwriting. 9.
Search and manage installed models in the library. 10. Recover from a
failed or interrupted job without repeating completed stages.

------------------------------------------------------------------------

## 17. Suggested implementation phases

### Phase 1 --- Foundation

-   Project structure.
-   FastAPI application.
-   Local web UI shell.
-   Configuration management.
-   SQLite schema and migrations.
-   Forge path validation.

### Phase 2 --- Source integration

-   Verify Civitai.red authorized interface.
-   URL parser.
-   Metadata provider adapter.
-   Model/version/file retrieval.
-   Preview retrieval.

### Phase 3 --- Import and review

-   Multi-URL import.
-   Version selection.
-   File selection.
-   Category classification.
-   Batch JSON generation and review.

### Phase 4 --- Download engine

-   Background jobs.
-   Progress reporting.
-   Retry/resume.
-   SHA256 duplicate detection.
-   Temporary staging and safe installation.

### Phase 5 --- Media processing

-   Preview download.
-   Center crop and resize.
-   Animated WebP generation.
-   Sidecar naming and validation.
-   Temporary original cleanup.

### Phase 6 --- Model library

-   Search and filters.
-   Model detail pages.
-   Metadata editing.
-   File and sidecar maintenance.
-   Version management.

### Phase 7 --- Compatibility and hardening

-   Forge Classic Neo compatibility tests.
-   Recovery testing.
-   Backup/restore.
-   Error handling.
-   Documentation and packaging.

------------------------------------------------------------------------

## 18. Open questions and deferred decisions

These should be resolved during implementation or a later requirements
pass:

-   Exact Civitai.red API/interface and authentication mechanism.
-   Exact Forge Classic Neo model discovery behavior for nested
    directories.
-   Exact sidecar JSON and animated WebP compatibility in the installed
    revision.
-   Whether the version folder should always be present or only when
    needed.
-   Whether a separate organized archive is necessary if Forge requires
    flat directories.
-   Whether to support unattended imports after the initial reviewed
    workflow is stable.
-   Whether to add optional animated GIF output later.
-   Whether to add additional source providers later.

------------------------------------------------------------------------

## 19. Core design principles

1.  **Local-first:** The user's files and database remain on their
    computer.
2.  **Review before download:** Version, file, category, and JSON
    choices are explicit.
3.  **No silent overwrites:** Existing assets are protected.
4.  **Content-based duplicate detection:** SHA256, not filenames alone.
5.  **Recoverable processing:** Each stage can be retried independently.
6.  **Source metadata fidelity:** Do not invent missing model
    information.
7.  **Sidecar consistency:** JSON and WebP basenames match their model
    file.
8.  **Forge compatibility first:** Directory organization must be
    validated against the actual target build.
9.  **Separate catalog:** Use `models.db`, leaving `photos.db`
    untouched.
10. **Extensible architecture:** Keep source adapters, download workers,
    metadata generation, media processing, and UI independent.
