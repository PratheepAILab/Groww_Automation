/**
 * Groww Contract Note Automation — Google Apps Script Web App Webhook
 *
 * Receives anonymized, PII-scrubbed `.txt` contract notes from GitHub Actions
 * and stores them idempotently inside the `Groww_Sanitized` Google Drive folder.
 *
 * Setup:
 *   1. Open https://script.google.com and create a new project.
 *   2. Paste this file into Code.gs and save.
 *   3. Go to Project Settings -> Script Properties and add:
 *        - WEBHOOK_SECRET   (required): A strong random secret matching GitHub Secret WEBHOOK_SECRET
 *        - DRIVE_FOLDER_ID  (optional): Specific Drive folder ID; if omitted, finds/creates "Groww_Sanitized"
 *   4. Click Deploy -> New deployment -> Type: Web app
 *        - Execute as: Me
 *        - Who has access: Anyone
 *   5. Copy the Web App URL (ending in /exec) into GitHub Secret DRIVE_WEBHOOK_URL.
 */

const DEFAULT_FOLDER_NAME = "Groww_Sanitized";
const ARCHIVE_MANIFEST_NAME = "_synced_archive.json";
const SAFE_FILENAME_REGEX = /^Groww_CN_\d{4}-\d{2}-\d{2}_[a-f0-9]{6}\.txt$/;
const MAX_CONTENT_CHARS = 5 * 1024 * 1024; // 5 MB safety cap

function doGet() {
  return _jsonResponse({
    ok: true,
    service: "Groww_Sanitized Drive Webhook",
  });
}

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return _jsonResponse({ ok: false, error: "Empty request body." });
    }

    let payload;
    try {
      payload = JSON.parse(e.postData.contents);
    } catch (parseErr) {
      return _jsonResponse({ ok: false, error: "Invalid JSON payload." });
    }

    const props = PropertiesService.getScriptProperties();
    const expectedSecret = (props.getProperty("WEBHOOK_SECRET") || "").trim();
    if (!expectedSecret) {
      return _jsonResponse({
        ok: false,
        error: "WEBHOOK_SECRET is not configured in Script Properties.",
      });
    }

    const providedSecret =
      typeof payload.secret === "string" ? payload.secret.trim() : "";
    if (!_timingSafeEquals(providedSecret, expectedSecret)) {
      return _jsonResponse({ ok: false, error: "Unauthorized." });
    }

    const folder = _getOrCreateTargetFolder(props);
    const action = payload.action;

    if (action === "list") {
      return _handleList(folder);
    }
    if (action === "upload") {
      return _handleUpload(folder, payload);
    }

    return _jsonResponse({ ok: false, error: "Unsupported action." });
  } catch (err) {
    return _jsonResponse({
      ok: false,
      error: "Internal error: " + (err && err.message ? err.message : String(err)),
    });
  }
}

function _loadArchivedFilenames(folder) {
  const archived = {};
  const matches = folder.getFilesByName(ARCHIVE_MANIFEST_NAME);
  while (matches.hasNext()) {
    const file = matches.next();
    if (file.isTrashed()) {
      continue;
    }
    try {
      const parsed = JSON.parse(file.getBlob().getDataAsString());
      if (Array.isArray(parsed)) {
        for (let i = 0; i < parsed.length; i++) {
          if (typeof parsed[i] === "string" && parsed[i].endsWith(".txt")) {
            archived[parsed[i]] = true;
          }
        }
      }
    } catch (err) {
      // Ignore malformed manifest rather than breaking sync
    }
    break;
  }
  return archived;
}

function _handleList(folder) {
  const seen = _loadArchivedFilenames(folder);
  const iterator = folder.getFiles();
  while (iterator.hasNext()) {
    const file = iterator.next();
    if (!file.isTrashed()) {
      const name = file.getName();
      if (name.endsWith(".txt")) {
        seen[name] = true;
      }
    }
  }
  return _jsonResponse({ ok: true, files: Object.keys(seen).sort() });
}

function _handleUpload(folder, payload) {
  const filename = typeof payload.filename === "string" ? payload.filename.trim() : "";
  const content = typeof payload.content === "string" ? payload.content : "";

  if (!SAFE_FILENAME_REGEX.test(filename)) {
    return _jsonResponse({
      ok: false,
      error: "Invalid filename format. Expected Groww_CN_YYYY-MM-DD_<6hex>.txt.",
    });
  }
  if (!content || content.length > MAX_CONTENT_CHARS) {
    return _jsonResponse({
      ok: false,
      error: "Content must be a non-empty string under 5 MB.",
    });
  }

  const lock = LockService.getScriptLock();
  lock.waitLock(15000);
  try {
    const archived = _loadArchivedFilenames(folder);
    if (archived[filename]) {
      return _jsonResponse({
        ok: true,
        status: "skipped",
        filename: filename,
        fileId: "archived",
      });
    }

    const existing = folder.getFilesByName(filename);
    while (existing.hasNext()) {
      const candidate = existing.next();
      if (!candidate.isTrashed()) {
        return _jsonResponse({
          ok: true,
          status: "skipped",
          filename: filename,
          fileId: candidate.getId(),
        });
      }
    }

    const created = folder.createFile(filename, content, MimeType.PLAIN_TEXT);
    return _jsonResponse({
      ok: true,
      status: "created",
      filename: filename,
      fileId: created.getId(),
    });
  } finally {
    lock.releaseLock();
  }
}

function _getOrCreateTargetFolder(props) {
  const configuredId = (props.getProperty("DRIVE_FOLDER_ID") || "").trim();
  if (configuredId) {
    return DriveApp.getFolderById(configuredId);
  }

  const existing = DriveApp.getRootFolder().getFoldersByName(DEFAULT_FOLDER_NAME);
  while (existing.hasNext()) {
    const folder = existing.next();
    if (!folder.isTrashed()) {
      return folder;
    }
  }
  return DriveApp.getRootFolder().createFolder(DEFAULT_FOLDER_NAME);
}

function _timingSafeEquals(a, b) {
  if (typeof a !== "string" || typeof b !== "string") {
    return false;
  }
  const len = Math.max(a.length, b.length);
  let mismatch = a.length === b.length ? 0 : 1;
  for (let i = 0; i < len; i++) {
    const ca = i < a.length ? a.charCodeAt(i) : 0;
    const cb = i < b.length ? b.charCodeAt(i) : 0;
    mismatch |= ca ^ cb;
  }
  return mismatch === 0;
}

function _jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
