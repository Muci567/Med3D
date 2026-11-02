import io
import hashlib
import json
import zipfile

import pytest

from scripts.fetch_han_validation import RemoteZip


class Response(io.BytesIO):
    def __init__(self, data, status, content_range):
        super().__init__(data)
        self.status, self.headers = status, {"Content-Range": content_range}

    def geturl(self):
        return "https://example.test/cdn"


def test_remote_zip_rejects_full_download_and_wrong_range(monkeypatch):
    for status, header in [(200, ""), (206, "bytes 1-19/20"), (206, "bytes 0-19/21")]:
        monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response(b"x" * 20, status, header))
        with pytest.raises(ValueError, match="exact requested ZIP range"):
            RemoteZip("https://example.test/archive", 20).read(2)


def test_remote_zip_caches_bounded_ranges_and_checks_short_response(monkeypatch):
    calls = []

    def open_range(request, **kwargs):
        calls.append(request)
        return Response(b"0123456789", 206, "bytes 0-9/10")

    monkeypatch.setattr("urllib.request.urlopen", open_range)
    remote = RemoteZip("https://example.test/archive", 10)
    assert remote.read(3) == b"012"
    assert remote.read(3) == b"345"
    remote.seek(-2, 2)
    assert remote.read() == b"89"
    assert len(calls) == 1
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response(b"short", 206, "bytes 0-9/10"))
    with pytest.raises(ValueError, match="Incomplete"):
        RemoteZip("https://example.test/archive", 10).read(10)


@pytest.mark.parametrize("changed", [False, True])
def test_server_reuses_verified_relay_manifest_but_refuses_changed_annotation(tmp_path, monkeypatch, changed):
    from scripts import fetch_han_validation as download
    payload = io.BytesIO()
    names = ["HaN-Seg/LICENSE.txt", "HaN-Seg/README.md"]
    for number in (1, 2):
        stem = f"case_{number:02d}"
        folder = f"HaN-Seg/set_1/{stem}"
        names.append(f"{folder}/{stem}_IMG_CT.nrrd")
        names.extend(f"{folder}/{stem}_OAR_{annotation}.seg.nrrd" for annotation in download.ANNOTATIONS.values())
    with zipfile.ZipFile(payload, "w") as archive:
        for name in names:
            archive.writestr(name, name.encode())
    raw = payload.getvalue()
    records = []
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for name in names:
            file = tmp_path / name
            file.parent.mkdir(parents=True, exist_ok=True)
            data = archive.read(name)
            file.write_bytes(data)
            records.append({"name": name, "bytes": len(data), "zip_crc32": f"{archive.getinfo(name).CRC:08x}",
                            "sha256": hashlib.sha256(data).hexdigest()})
    (tmp_path / "source-relay.json").write_text(json.dumps({"doi": "10.5281/zenodo.7442914",
        "archive_bytes": download.SIZE, "members": records}), encoding="utf-8")
    monkeypatch.setattr(download, "RemoteZip", lambda **kwargs: io.BytesIO(raw))
    target = tmp_path / names[-1]
    if changed:
        target.write_bytes(b"changed annotation")
        with pytest.raises(ValueError, match="refusing overwrite"):
            download.fetch(tmp_path)
        assert target.read_bytes() == b"changed annotation"
    else:
        result = download.fetch(tmp_path)
        assert len(result["members"]) == len(names)
        assert target.read_bytes() == names[-1].encode()
        assert not list(tmp_path.rglob("*.part"))
        original_hash = download.sha256

        def interrupted_hash(path):
            if path.name == names[2].rsplit("/", 1)[1]:
                raise OSError("simulated interruption")
            return original_hash(path)

        monkeypatch.setattr(download, "sha256", interrupted_hash)
        with pytest.raises(OSError, match="simulated interruption"):
            download.fetch(tmp_path)
        assert len(json.loads((tmp_path / "source.json").read_text())["members"]) == len(names)
        monkeypatch.setattr(download, "sha256", original_hash)
        assert len(download.fetch(tmp_path)["members"]) == len(names)


def test_zip_ranges_resume_without_network_and_reject_corruption(tmp_path, monkeypatch):
    from scripts import fetch_han_validation as download
    monkeypatch.setattr(download, "BLOCK", 4)
    raw = b"0123456789"
    calls = []

    def open_range(request, **kwargs):
        first, last = map(int, request.headers["Range"].split("=")[1].split("-"))
        calls.append((first, last))
        return Response(raw[first:last + 1], 206, f"bytes {first}-{last}/{len(raw)}")

    monkeypatch.setattr("urllib.request.urlopen", open_range)
    assert RemoteZip("https://example.test/archive", len(raw), cache_dir=tmp_path).read() == raw
    assert calls == [(0, 3), (4, 7), (8, 9)]
    calls.clear()
    assert RemoteZip("https://example.test/archive", len(raw), cache_dir=tmp_path).read() == raw
    assert not calls
    (tmp_path / "4").write_bytes(b"xxxx")
    with pytest.raises(ValueError, match="was changed"):
        RemoteZip("https://example.test/archive", len(raw), cache_dir=tmp_path).read()
    with pytest.raises(ValueError, match="another source"):
        RemoteZip("https://example.test/other", len(raw), cache_dir=tmp_path)


def test_checkpoint_download_failure_is_bounded_and_resumes_verified_chunks(tmp_path, monkeypatch):
    from scripts.prepare_member1_specialty import download_ranges
    raw = bytes(range(256)) * 12
    calls, failing = [], True

    def open_range(request, **kwargs):
        first, last = map(int, request.headers["Range"].split("=")[1].split("-"))
        calls.append((first, last))
        if failing and first == 1024:
            raise OSError("simulated network failure")
        return Response(raw[first:last + 1], 206, f"bytes {first}-{last}/{len(raw)}")

    monkeypatch.setattr("urllib.request.urlopen", open_range)
    archive = tmp_path / "model.zip"
    with pytest.raises(OSError, match="simulated network failure"):
        download_ranges("https://example.test/weights", archive, workers=1, chunk_bytes=1024)
    assert calls == [(0, 0), (0, 1023)] + [(1024, 2047)] * 3
    assert not archive.exists()
    failing = False
    calls.clear()
    download_ranges("https://example.test/weights", archive, workers=2, chunk_bytes=1024)
    assert archive.read_bytes() == raw
    assert (0, 1023) not in calls
    assert set(calls) == {(0, 0), (1024, 2047), (2048, 3071)}


def test_zip_prefetch_only_reads_selected_blocks_and_reuses_them(tmp_path, monkeypatch):
    from scripts import fetch_han_validation as download
    monkeypatch.setattr(download, "BLOCK", 4)
    raw, calls = b"0123456789abcdefghij", []

    def open_range(request, **kwargs):
        first, last = map(int, request.headers["Range"].split("=")[1].split("-"))
        calls.append((first, last))
        return Response(raw[first:last + 1], 206, f"bytes {first}-{last}/{len(raw)}")

    monkeypatch.setattr("urllib.request.urlopen", open_range)
    remote = RemoteZip("https://example.test/archive", len(raw), cache_dir=tmp_path)
    remote.prefetch([(5, 9), (6, 8)], workers=2)
    assert sorted(calls) == [(4, 7), (8, 11)]
    calls.clear()
    remote.seek(5)
    assert remote.read(4) == b"5678"
    assert not calls
    with pytest.raises(ValueError, match="outside the archive"):
        remote.prefetch([(0, 21)])
