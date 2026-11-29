"""Build the v2 asset manifest and upload the bundle, files first and the manifest last."""

import argparse
import hashlib
import json
import mimetypes
import os
import sys
import time
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import quote, urlsplit

from .asset_paths import asset_cache_directory
from .asset_sync import ASSET_PREFIX, azure_blob_url

DEFAULT_FOOTAGE = Path.home() / "ssd-footage-v2" / "footage"
DEFAULT_MANIFEST = Path.home() / "ssd-footage-v2" / "manifest.json"
SAS_VARIABLE = "DEMO_ASSETS_UPLOAD_SAS_URL"
FOOTAGE_FOLDER = "footage/"
DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env.local"
ATTEMPTS = 5
FIRST_BACKOFF_SECONDS = 1
PROGRESS_EVERY = 500
TRANSIENT_STATUSES = {408, 429, 500, 502, 503, 504}
SMALL_BLOB_BYTES = 8 * 1024 * 1024
SMALL_BLOB_TIMEOUT_SECONDS = 60
LARGE_BLOB_TIMEOUT_SECONDS = 300


class UploadError(Exception):
    pass


class HttpStatusError(OSError):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


def is_transient(error):
    if isinstance(error, HttpStatusError):
        return error.status in TRANSIENT_STATUSES
    return isinstance(error, (TimeoutError, ConnectionError, HTTPException))


def load_env_file(path):
    """KEY=VALUE lines read literally, so unquoted `&` in a SAS URL survives."""
    values = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def file_digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def build_manifest(footage_dir, cache_dir, v1_manifest, generated_at=None):
    """New footage plus the v1 crops, each crop re-hashed against v1 so a bad cache cannot be published."""
    files = []
    for entry in v1_manifest["files"]:
        name = entry["path"]
        if name.startswith(FOOTAGE_FOLDER):
            path = footage_dir / name.removeprefix(FOOTAGE_FOLDER)
            files.append({"path": name, "size": path.stat().st_size, "sha256": file_digest(path)})
            continue
        path = cache_dir / name
        if path.stat().st_size != entry["size"] or file_digest(path) != entry["sha256"]:
            raise ValueError(f"Cached file differs from the v1 manifest: {name}")
        files.append(dict(entry))
    return {
        "version": 1,
        "generatedAt": generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "totalBytes": sum(entry["size"] for entry in files),
        "files": files,
    }


def local_path(name, footage_dir, cache_dir):
    if name.startswith(FOOTAGE_FOLDER):
        return footage_dir / name.removeprefix(FOOTAGE_FOLDER)
    return cache_dir / name


def upload_plan(manifest, footage_dir, cache_dir, manifest_path=None):
    """(local file, blob name) pairs: every manifest file, then the manifest itself."""
    plan = []
    for entry in manifest["files"]:
        path = local_path(entry["path"], footage_dir, cache_dir)
        if path.stat().st_size != entry["size"]:
            raise ValueError(f"Local file differs from the manifest: {entry['path']}")
        plan.append((path, f"{ASSET_PREFIX}/{entry['path']}"))
    plan.append((manifest_path or Path("manifest.json"), f"{ASSET_PREFIX}/manifest.json"))
    return plan


def put_blob(url, path):
    parts = urlsplit(url)
    size = path.stat().st_size
    timeout = SMALL_BLOB_TIMEOUT_SECONDS if size < SMALL_BLOB_BYTES else LARGE_BLOB_TIMEOUT_SECONDS
    connection = HTTPSConnection(parts.netloc, timeout=timeout)
    try:
        with path.open("rb") as body:
            connection.request(
                "PUT",
                f"{parts.path}?{parts.query}",
                body=body,
                headers={
                    "x-ms-blob-type": "BlockBlob",
                    "x-ms-version": "2021-08-06",
                    "Content-Length": str(size),
                    "Content-Type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                },
            )
            status = connection.getresponse().status
        if status != 201:
            raise HttpStatusError(status)
    finally:
        connection.close()


def put_with_retry(put, url, path, sleep):
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return put(url, path)
        except Exception as error:
            if attempt == ATTEMPTS or not is_transient(error):
                raise
            sleep(FIRST_BACKOFF_SECONDS * 2 ** (attempt - 1))


def upload(plan, sas_url, put=put_blob, sleep=time.sleep, progress=print):
    parts = azure_blob_url(sas_url)
    base = f"{parts.scheme}://{parts.netloc}/demo-assets/"
    for path, blob in plan:
        if not blob.startswith(f"{ASSET_PREFIX}/"):
            raise ValueError(f"Refusing to write outside {ASSET_PREFIX}/: {blob}")
    for done, (path, blob) in enumerate(plan, 1):
        try:
            put_with_retry(put, f"{base}{quote(blob)}?{parts.query}", path, sleep)
        except Exception as error:
            raise UploadError(f"Upload failed for {blob}: {type(error).__name__}") from None
        if done % PROGRESS_EVERY == 0:
            progress(f"{done}/{len(plan)} blobs uploaded")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "upload"):
        command = commands.add_parser(name)
        command.add_argument("--footage", type=Path, default=DEFAULT_FOOTAGE)
        command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
        command.add_argument("--cache", type=Path, default=None)
    commands.choices["upload"].add_argument("--dry-run", action="store_true")
    commands.choices["upload"].add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    args = parser.parse_args(argv)
    cache = args.cache or asset_cache_directory()

    if args.command == "build":
        v1 = json.loads((cache / "manifest.json").read_text(encoding="utf-8"))
        manifest = build_manifest(args.footage, cache, v1)
        args.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        print(f"{args.manifest}: {len(manifest['files'])} files, {manifest['totalBytes']} bytes")
        return

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    plan = upload_plan(manifest, args.footage, cache, args.manifest)
    if args.dry_run:
        for path, blob in plan:
            print(f"{path} -> {blob}")
        print(f"{len(plan)} blobs, manifest last; nothing sent")
        return
    sas = os.environ.get(SAS_VARIABLE) or load_env_file(args.env_file).get(SAS_VARIABLE)
    if not sas:
        sys.exit(f"{SAS_VARIABLE} is not set in the environment or {args.env_file}")
    try:
        upload(plan, sas, put_blob)
    except (UploadError, ValueError) as error:
        sys.exit(str(error))
    print(f"Uploaded {len(plan)} blobs under {ASSET_PREFIX}/")


if __name__ == "__main__":
    main()
