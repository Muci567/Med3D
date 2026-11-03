import hashlib
import json
import tarfile

import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image
import scripts.fetch_liver_adaptation as downloader


def fixture_source(tmp_path, monkeypatch):
    archive = bytearray(512)
    members = []
    for folder in ("imagesTr", "labelsTr"):
        file = tmp_path / (folder + ".nii.gz")
        is_image = folder == "imagesTr"
        write_image(ImageVolume(np.full((5, 4, 3), 30 if is_image else 2), np.eye(4), "CT",
                                "HU" if is_image else "label", "image" if is_image else "label"), file)
        content = file.read_bytes()
        header = tarfile.TarInfo(f"Task03_Liver/{folder}/liver_74.nii.gz")
        header.size = len(content)
        offset = len(archive) + 512
        archive.extend(header.tobuf())
        archive.extend(content)
        archive.extend(bytes((-len(content)) % 512))
        members.append({"name": header.name, "size": len(content), "offset": offset, "sha256": None})
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"archive_url": "https://pinned.test/archive.tar", "archive_bytes": len(archive),
                                  "members": members, "additional_patients": [74]}))
    monkeypatch.setattr(downloader, "SOURCES", source)

    def get(url, start, end, total):
        assert url == "https://pinned.test/archive.tar" and total == len(archive)
        return bytes(archive[start:end+1])

    monkeypatch.setattr(downloader, "read_range", get)
    return members


def test_new_sources_pin_first_download_hashes_and_reject_later_changes(tmp_path, monkeypatch):
    members = fixture_source(tmp_path, monkeypatch)
    workspace = tmp_path / "server"
    verified = downloader.fetch(workspace)
    record = json.loads(verified.read_text())
    for member in record["members"]:
        file = workspace / "data/msd_liver" / member["name"]
        assert member["sha256"] == hashlib.sha256(file.read_bytes()).hexdigest()
    assert downloader.fetch(workspace) == verified
    file = workspace / "data/msd_liver" / members[0]["name"]
    file.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        downloader.fetch(workspace)


def test_unregistered_existing_new_data_is_not_silently_trusted(tmp_path, monkeypatch):
    members = fixture_source(tmp_path, monkeypatch)
    workspace = tmp_path / "server"
    file = workspace / "data/msd_liver" / members[0]["name"]
    file.parent.mkdir(parents=True)
    file.write_bytes(b"unrelated")
    with pytest.raises(RuntimeError, match="preparation failed"):
        downloader.fetch(workspace)
    assert file.read_bytes() == b"unrelated"
    assert not (workspace / "data/msd_liver/adaptation-source-verified.json").exists()


def test_additional_frozen_audit_uses_separate_receipt_without_changing_training_sources(tmp_path, monkeypatch):
    fixture_source(tmp_path, monkeypatch)
    workspace = tmp_path / "server"
    original = workspace / "data/msd_liver/adaptation-source-verified.json"
    original.parent.mkdir(parents=True)
    original.write_bytes(b'{"previous_training_sources":true}')
    old_bytes = original.read_bytes()
    options = {"sources_path": downloader.SOURCES, "preparation_name": "audit-preparation", "verified_name": "audit-sources.json"}
    receipt = downloader.fetch(workspace, **options)
    assert receipt.name == "audit-sources.json" and receipt.exists()
    assert downloader.fetch(workspace, **options) == receipt
    assert original.read_bytes() == old_bytes
