"""Build the v2 asset manifest and upload the bundle, files first and the manifest last."""

import argparse
import hashlib
import json
import mimetypes
import os
import sys
from datetime import datetime, timezone
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import quote, urlsplit

from .asset_paths import asset_cache_directory
from .asset_sync import ASSET_PREFIX, azure_blob_url

DEFAULT_FOOTAGE = Path.home() / "ssd-footage-v2" / "footage"
DEFAULT_MANIFEST = Path.home() / "ssd-footage-v2" / "manifest.json"
SAS_VARIABLE = "DEMO_ASSETS_UPLOAD_SAS_URL"
FOOTAGE_FOLDER = "footage/"


class UploadError(Exception):
    pass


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
    connection = HTTPSConnection(parts.netloc, timeout=300)
    try:
        with path.open("rb") as body:
            connection.request(
                "PUT",
                f"{parts.path}?{parts.query}",
                body=body,
                headers={
                    "x-ms-blob-type": "BlockBlob",
                    "x-ms-version": "2021-08-06",
                    "Content-Length": str(path.stat().st_size),
                    "Content-Type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                },
            )
            status = connection.getresponse().status
        if status != 201:
            raise OSError(f"HTTP {status}")
    finally:
        connection.close()


def upload(plan, sas_url, put=put_blob):
    parts = azure_blob_url(sas_url)
    base = f"{parts.scheme}://{parts.netloc}/demo-assets/"
    for path, blob in plan:
        if not blob.startswith(f"{ASSET_PREFIX}/"):
            raise ValueError(f"Refusing to write outside {ASSET_PREFIX}/: {blob}")
    for path, blob in plan:
        try:
            put(f"{base}{quote(blob)}?{parts.query}", path)
        except Exception as error:
            raise UploadError(f"Upload failed for {blob}: {type(error).__name__}") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "upload"):
        command = commands.add_parser(name)
        command.add_argument("--footage", type=Path, default=DEFAULT_FOOTAGE)
        command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
        command.add_argument("--cache", type=Path, default=None)
    commands.choices["upload"].add_argument("--dry-run", action="store_true")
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
    sas = os.environ.get(SAS_VARIABLE)
    if not sas:
        sys.exit(f"{SAS_VARIABLE} is not set")
    try:
        upload(plan, sas)
    except (UploadError, ValueError) as error:
        sys.exit(str(error))
    print(f"Uploaded {len(plan)} blobs under {ASSET_PREFIX}/")


if __name__ == "__main__":
    main()
