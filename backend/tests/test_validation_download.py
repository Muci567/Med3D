import hashlib
import io
import tarfile

import pytest

from scripts import fetch_liver_validation as download


@pytest.mark.parametrize("status,content_range,payload", [
    (200, None, b"a" * 20),
    (206, "bytes 0-3/100", b"abcd"),
    (206, "bytes 10-13/100", b"ab"),
    (206, "bytes 10-13/100", b"abcde"),
])
def test_download_refuses_ignored_wrong_or_incomplete_range(monkeypatch, status, content_range, payload):
    calls = []

    def response(request, **kwargs):
        calls.append(request.get_header("Range"))
        stream = io.BytesIO(payload)
        stream.status = status
        stream.headers = {"Content-Range": content_range}
        return stream

    monkeypatch.setattr(download.urllib.request, "urlopen", response)
    with pytest.raises(ValueError):
        download.read_range("https://example.test/archive.tar", 10, 13, 100)
    assert calls == ["bytes=10-13"] * 3


def test_resumed_member_is_validated_before_atomic_publish(tmp_path, monkeypatch):
    payload = b"a small compressed image payload"
    member = tarfile.TarInfo("Task03_Liver/imagesTr/liver_0.nii.gz")
    member.size = len(payload)
    archive = member.tobuf() + payload
    entry = {"name": member.name, "offset": 512, "size": len(payload),
             "sha256": hashlib.sha256(payload).hexdigest()}
    target = tmp_path / member.name
    target.parent.mkdir(parents=True)
    partial = target.with_name(target.name + ".part")
    partial.write_bytes(payload[:5])
    calls = []

    def read(url, start, end, total):
        calls.append((start, end))
        assert total == len(archive)
        return archive[start:end+1]

    monkeypatch.setattr(download, "read_range", read)
    monkeypatch.setattr(download, "CHUNK_SIZE", 7)
    download.fetch_member(entry, tmp_path, "https://example.test/archive.tar", len(archive))
    assert calls[:2] == [(0, 511), (517, 523)]
    assert target.read_bytes() == payload and not partial.exists()
    count = len(calls)
    download.fetch_member(entry, tmp_path, "unused", len(archive))
    assert len(calls) == count
    target.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="refusing to replace"):
        download.fetch_member(entry, tmp_path, "unused", len(archive))


def test_wrong_member_hash_does_not_publish_image(tmp_path, monkeypatch):
    payload = b"broken"
    header = tarfile.TarInfo("image.nii.gz")
    header.size = len(payload)
    archive = header.tobuf() + payload
    monkeypatch.setattr(download, "read_range", lambda url, start, end, total: archive[start:end+1])
    entry = {"name": header.name, "offset": 512, "size": len(payload), "sha256": "0" * 64}
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        download.fetch_member(entry, tmp_path, "unused", len(archive))
    assert not (tmp_path / header.name).exists()
