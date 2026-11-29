import hashlib
import json

import pytest

from backend.publish_assets import UploadError, build_manifest, upload_plan, upload

SAS = "https://teststore.blob.core.windows.net/demo-assets?sig=private-test-value"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def bundle(tmp_path):
    footage = tmp_path / "new-footage"
    footage.mkdir()
    (footage / "Cba002.mp4").write_bytes(b"new-hevc-002")
    cache = tmp_path / "cache"
    (cache / "windshield-crops/sample").mkdir(parents=True)
    (cache / "footage").mkdir()
    (cache / "footage/Cba002.mp4").write_bytes(b"old-h264-002")
    crop = b"jpeg-bytes"
    (cache / "windshield-crops/sample/1.jpg").write_bytes(crop)
    v1 = {
        "version": 1,
        "generatedAt": "2026-01-01T00:00:00Z",
        "files": [
            {"path": "footage/Cba002.mp4", "size": 12, "sha256": sha(b"old-h264-002")},
            {"path": "windshield-crops/sample/1.jpg", "size": len(crop), "sha256": sha(crop)},
        ],
    }
    return footage, cache, v1


def test_manifest_lists_new_footage_and_existing_crops(bundle):
    footage, cache, v1 = bundle
    manifest = build_manifest(footage, cache, v1, generated_at="2026-11-29T10:00:00Z")
    assert manifest == {
        "version": 1,
        "generatedAt": "2026-11-29T10:00:00Z",
        "totalBytes": 12 + 10,
        "files": [
            {"path": "footage/Cba002.mp4", "size": 12, "sha256": sha(b"new-hevc-002")},
            {"path": "windshield-crops/sample/1.jpg", "size": 10, "sha256": sha(b"jpeg-bytes")},
        ],
    }


def test_manifest_rejects_a_crop_that_differs_from_v1(bundle):
    footage, cache, v1 = bundle
    (cache / "windshield-crops/sample/1.jpg").write_bytes(b"tampered!!")
    with pytest.raises(ValueError, match="windshield-crops/sample/1.jpg"):
        build_manifest(footage, cache, v1, generated_at="x")


def test_manifest_rejects_missing_new_footage(bundle):
    footage, cache, v1 = bundle
    (footage / "Cba002.mp4").unlink()
    with pytest.raises(FileNotFoundError):
        build_manifest(footage, cache, v1, generated_at="x")


def test_upload_plan_puts_files_before_the_manifest_all_under_v2(bundle):
    footage, cache, v1 = bundle
    manifest = build_manifest(footage, cache, v1, generated_at="x")
    plan = upload_plan(manifest, footage, cache)
    assert [blob for _, blob in plan] == [
        "v2/footage/Cba002.mp4",
        "v2/windshield-crops/sample/1.jpg",
        "v2/manifest.json",
    ]
    assert plan[0][0] == footage / "Cba002.mp4"
    assert plan[1][0] == cache / "windshield-crops/sample/1.jpg"


def test_upload_sends_in_plan_order_to_v2_and_never_v1(bundle):
    footage, cache, v1 = bundle
    manifest = build_manifest(footage, cache, v1, generated_at="x")
    plan = upload_plan(manifest, footage, cache)
    sent = []
    upload(plan, SAS, lambda url, path: sent.append((url, path)))
    assert [url.split("?")[0] for url, _ in sent] == [
        "https://teststore.blob.core.windows.net/demo-assets/v2/footage/Cba002.mp4",
        "https://teststore.blob.core.windows.net/demo-assets/v2/windshield-crops/sample/1.jpg",
        "https://teststore.blob.core.windows.net/demo-assets/v2/manifest.json",
    ]
    assert all(url.endswith("?sig=private-test-value") for url, _ in sent)
    assert not any("/v1/" in url for url, _ in sent)


def test_upload_refuses_to_write_under_v1(tmp_path):
    with pytest.raises(ValueError, match="v1"):
        upload([(tmp_path, "v1/manifest.json")], SAS, lambda *_: pytest.fail("sent"))


def test_upload_stops_before_the_manifest_when_a_file_fails_and_hides_the_sas(bundle):
    footage, cache, v1 = bundle
    plan = upload_plan(build_manifest(footage, cache, v1, generated_at="x"), footage, cache)
    sent = []

    def put(url, path):
        sent.append(url)
        raise OSError(f"failed {url}")

    with pytest.raises(UploadError) as error:
        upload(plan, SAS, put)
    assert len(sent) == 1
    assert "private-test-value" not in str(error.value)
    assert "v2/footage/Cba002.mp4" in str(error.value)
