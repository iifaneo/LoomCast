"""Integrity and no-overwrite contract, without using a real distribution folder."""
import importlib.util
import os
from pathlib import Path
import re
from zipfile import ZipFile

import pytest


def load_release():
    script = Path(__file__).resolve().parents[1] / "packaging" / "release.py"
    spec = importlib.util.spec_from_file_location("loomcast_release", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load_release()


@pytest.fixture
def staged(tmp_path):
    folder = tmp_path / "unpublished"
    for name in release.REQUIRED:
        path = folder / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(name.encode("utf-8"))
    release.write_manifest(folder)
    return folder


def test_portable_manuals_use_bundled_files(staged):
    release.copy_docs(staged)
    intro = (staged / "README.md").read_text(encoding="utf-8")
    assert "## English" in intro and "## " + "\u7b80\u4f53\u4e2d\u6587" in intro
    assert "base_male" in intro and "base_female" in intro
    for name in release.MANUALS:
        source = staged / name
        for link in re.findall(r"\]\(([^)]+)\)", source.read_text(encoding="utf-8")):
            dest = link.partition("#")[0]
            if dest and not dest.startswith(("http:", "https:")):
                target = (source.parent / dest).resolve()
                assert target.is_relative_to(staged) and target.is_file(), (name, link)


def test_release_round_trip_and_old_workspace_untouched(staged, tmp_path):
    out = tmp_path / "dist"
    old = out / "LoomCast" / "workspace" / "dna" / "Old draft.json"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"keep")
    expected = release.verify(staged)
    release.write_manifest(staged)
    assert release.verify(staged) == expected
    release.publish(staged, out)
    target = out / release.NAME
    archive = out / (release.NAME + ".zip")
    assert (out / (archive.name + ".sha256")).read_text().split() == [release.digest(archive), archive.name]
    assert release.verify(target) == expected
    release.verify_archive(archive, expected)
    with pytest.raises(FileExistsError):
        release.publish(staged, out)
    assert old.read_bytes() == b"keep"
    assert not list(out.glob(".loomcast-release-*"))


@pytest.mark.parametrize("change", ["add", "remove", "modify", "manifest", "runtime"])
def test_unverified_build_cannot_be_released(staged, change, tmp_path):
    if change == "add":
        (staged / "unexpected.bin").write_bytes(b"new file")
    elif change == "remove":
        (staged / "LoomCast.exe").unlink()
    elif change == "modify":
        (staged / "geometry" / "index.json").write_bytes(b"new index")
    elif change == "manifest":
        (staged / release.SUMS).write_text("partial")
    else:
        data = staged / "WORKSPACE"
        data.mkdir()
        with pytest.raises(RuntimeError):
            release.write_manifest(staged)
    with pytest.raises(RuntimeError):
        release.publish(staged, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_archive_payload_is_verified(staged, tmp_path):
    expected = release.verify(staged)
    path = tmp_path / "edited.zip"
    with ZipFile(path, "x") as archive:
        for name in expected:
            archive.writestr(release.NAME + "/" + name, b"fault" if name == "LICENSE" else (staged / name).read_bytes())
    with pytest.raises(RuntimeError, match="Corrupt zip member"):
        release.verify_archive(path, expected)


def test_staging_failure_cleans_only_its_own_files(tmp_path):
    keep = tmp_path / "illustration.psd"
    keep.write_bytes(b"original")
    with pytest.raises(ValueError):
        with release.release_staging(tmp_path, "../other"):
            pytest.fail("invalid staging prefix")
    with pytest.raises(OSError, match="test interruption"):
        with release.release_staging(tmp_path, "sdk") as stage:
            assert stage.parent == tmp_path.resolve()
            (stage / "partial.whl").write_bytes(b"incomplete")
            raise OSError("test interruption")
    assert list(tmp_path.iterdir()) == [keep]
    assert keep.read_bytes() == b"original"


@pytest.mark.skipif(os.name != "nt", reason="Windows access control")
def test_published_files_can_inherit_destination_permissions(staged, tmp_path):
    import ctypes as ct

    out = tmp_path / "Release folder"
    release.publish(staged, out)
    get_security = ct.WinDLL("advapi32", use_last_error=True).GetFileSecurityW
    control = ct.WinDLL("advapi32", use_last_error=True).GetSecurityDescriptorControl
    for path in (*out.iterdir(), out / release.NAME / "LoomCast.exe"):
        required = ct.c_ulong()
        get_security(str(path), 4, None, 0, ct.byref(required))
        assert required.value > 0
        data = ct.create_string_buffer(required.value)
        assert get_security(str(path), 4, data, len(data), ct.byref(required))
        flags = ct.c_ushort()
        version = ct.c_ulong()
        assert control(data, ct.byref(flags), ct.byref(version))
        assert not flags.value & 0x1000, f"SE_DACL_PROTECTED set on {path}"
