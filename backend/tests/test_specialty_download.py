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
    monkeypatch.setattr(download, "RemoteZip", lambda: io.BytesIO(raw))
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
