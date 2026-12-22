# The `.lodovico` project file (format version 1)

A zip file, recognised by its contents. Entries, in order:

| Entry | Stored | Content |
|-------|--------|---------|
| `mimetype` | uncompressed, **first** | `application/x-lodovico-project` (like EPUB, so tools can recognise it from the first bytes) |
| `lodovico-project.json` | | `{"format": "lodovico-project-file", "format_version": 1, "schema_version", "lodovico_version", "title", "project_id", "pages", "sources", "has_autosave", "packed", "unpacked_bytes"}`: what the file holds, readable without unpacking |
| `manifest.json`, `project.mei` | | the project (corrections, rejections, rights, provenance) and its MEI |
| `sources/*`, `derived/*` | | originals and working images, flat names, byte for byte |
| `autosave/manifest.json` | | optional: unsaved editing work |

Anything else in the archive is refused (other names, subfolders, `..`, absolute or
Windows paths, control characters, names that differ only by case, links, encrypted entries).

**Versions.** `format_version` is bumped only for changes an older Lodovico cannot read;
a file with a higher number is refused with a message and nothing is written. An archive
with no `mimetype` entry but a `manifest.json` is a *legacy* pack (a plain zip written by
`lodovico pack` before this format) and is still opened.

**Opening** (`lodovico.archive.open_archive`): scan the entries (names, links, encryption,
sizes, compression ratio, member count, declared total) before writing anything; read and
validate the manifest (a newer project schema is refused); unpack to a hidden folder next
to the destination counting the real bytes written and hashing each file; compare the
SHA-256 of every original (`sources[].sha256`) and working image (`pages[].image_sha256`)
with the manifest, listing mismatches as `changed` or `missing` (refused unless
`accept_damaged`); then rename into place. The destination must not exist (`ProjectExists`
carries a free name). On any failure or cancel the hidden folder is removed.

**Service routes** (all need the session token; mutating ones the CSRF header):
`POST /api/p/{h}/export/lodovico` (job; result has a one-time `download` id),
`GET /api/exports/{id}`, `GET /api/archive/info`, `PUT /api/archive/upload?name=`
(streamed to disk, limited by `LODOVICO_MAX_ARCHIVE_UPLOAD_BYTES`), `POST /api/archive/inspect`,
`POST /api/archive/open` (job, cancellable), `DELETE /api/archive/incoming/{id}`.
Scratch files live under `<config dir>/transfers/` and are removed when used, when
cancelled, after two hours, and at start-up.
