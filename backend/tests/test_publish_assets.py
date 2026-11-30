import hashlib
import json

import pytest

from backend.publish_assets import HttpStatusError, UploadError, build_manifest, load_env_file, main, upload_plan, upload

HOST = ".".join(("teststore", "blob", "core", "windows", "net"))
SAS = f"https://{HOST}/demo-assets?sample=private-test-value"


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
    plan = upload_plan(manifest, footage, cache, footage / "manifest.json")
    assert [blob for _, blob in plan] == [
        "v2/footage/Cba002.mp4",
        "v2/windshield-crops/sample/1.jpg",
        "v2/manifest.json",
    ]
    assert plan[0][0] == footage / "Cba002.mp4"
    assert plan[1][0] == cache / "windshield-crops/sample/1.jpg"


def test_upload_plan_rejects_a_local_file_with_the_manifest_size_but_another_hash(bundle):
    footage, cache, v1 = bundle
    manifest = build_manifest(footage, cache, v1, generated_at="x")
    (footage / "Cba002.mp4").write_bytes(b"NEW-HEVC-002")
    with pytest.raises(ValueError, match="Cba002.mp4"):
        upload_plan(manifest, footage, cache, footage / "manifest.json")


def test_upload_sends_in_plan_order_to_v2_and_never_v1(bundle):
    footage, cache, v1 = bundle
    manifest = build_manifest(footage, cache, v1, generated_at="x")
    plan = upload_plan(manifest, footage, cache, footage / "manifest.json")
    sent = []
    upload(plan, SAS, lambda url, path: sent.append((url, path)))
    assert [url.split("?")[0] for url, _ in sent] == [
        f"https://{HOST}/demo-assets/v2/footage/Cba002.mp4",
        f"https://{HOST}/demo-assets/v2/windshield-crops/sample/1.jpg",
        f"https://{HOST}/demo-assets/v2/manifest.json",
    ]
    assert all(url.endswith("?sample=private-test-value") for url, _ in sent)
    assert not any("/v1/" in url for url, _ in sent)


def test_upload_refuses_to_write_under_v1(tmp_path):
    with pytest.raises(ValueError, match="v1"):
        upload([(tmp_path, "v1/manifest.json")], SAS, lambda *_: pytest.fail("sent"))


def test_upload_stops_before_the_manifest_when_a_file_fails_and_hides_the_sas(bundle):
    footage, cache, v1 = bundle
    plan = upload_plan(build_manifest(footage, cache, v1, generated_at="x"), footage, cache, footage / "manifest.json")
    sent = []

    def put(url, path):
        sent.append(url)
        raise OSError(f"failed {url}")

    with pytest.raises(UploadError) as error:
        upload(plan, SAS, put)
    assert len(sent) == 1
    assert "private-test-value" not in str(error.value)
    assert "v2/footage/Cba002.mp4" in str(error.value)


def flaky(failures):
    calls = []

    def put(url, path):
        calls.append(url)
        if len(calls) <= len(failures):
            raise failures[len(calls) - 1]

    return put, calls


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionResetError(), HttpStatusError(503), HttpStatusError(429)])
def test_upload_retries_a_transient_failure_with_growing_backoff(tmp_path, error):
    put, calls = flaky([error, error])
    waits = []
    upload([(tmp_path, "v2/a.jpg")], SAS, put, sleep=waits.append)
    assert len(calls) == 3
    assert waits == [1, 2]


def test_upload_does_not_retry_a_non_transient_failure(tmp_path):
    put, calls = flaky([HttpStatusError(403)])
    with pytest.raises(UploadError, match="v2/a.jpg: HttpStatusError"):
        upload([(tmp_path, "v2/a.jpg")], SAS, put, sleep=lambda s: pytest.fail("slept"))
    assert len(calls) == 1


def test_upload_gives_up_after_five_attempts_naming_only_blob_and_error_type(tmp_path):
    put, calls = flaky([TimeoutError(f"slow {SAS}")] * 9)
    with pytest.raises(UploadError) as error:
        upload([(tmp_path, "v2/a.jpg")], SAS, put, sleep=lambda s: None)
    assert len(calls) == 5
    assert str(error.value) == "Upload failed for v2/a.jpg: TimeoutError"


def test_upload_reports_progress_every_500_blobs_without_urls(tmp_path):
    plan = [(tmp_path, f"v2/{n}.jpg") for n in range(1000)]
    lines = []
    upload(plan, SAS, lambda url, path: None, progress=lines.append)
    assert lines == ["500/1000 blobs uploaded", "1000/1000 blobs uploaded"]


def test_load_env_file_reads_an_unquoted_sas_url_containing_ampersands(tmp_path):
    env = tmp_path / ".env.local"
    url = "https://h/c?first=1&second=a%2Bb&third=2"
    env.write_text(f'# c\nOTHER="x y"\nDEMO_ASSETS_UPLOAD_SAS_URL={url}\n')
    assert load_env_file(env) == {"OTHER": "x y", "DEMO_ASSETS_UPLOAD_SAS_URL": url}
    assert load_env_file(tmp_path / "missing") == {}


def test_main_upload_takes_the_sas_from_the_env_file(bundle, tmp_path, monkeypatch):
    footage, cache, v1 = bundle
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(build_manifest(footage, cache, v1, generated_at="x")))
    env = tmp_path / "env"
    env.write_text(f"DEMO_ASSETS_UPLOAD_SAS_URL={SAS}&more=1\n")
    monkeypatch.delenv("DEMO_ASSETS_UPLOAD_SAS_URL", raising=False)
    urls = []
    monkeypatch.setattr("backend.publish_assets.put_blob", lambda url, path: urls.append(url))
    main(["upload", "--footage", str(footage), "--cache", str(cache), "--manifest", str(manifest_path), "--env-file", str(env)])
    assert len(urls) == 3 and all("more=1" in url for url in urls)
