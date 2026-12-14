"""tools/build_release.py: the Homedroid release tarball is reproducible and holds only runtime files."""
import importlib.util
import tarfile

from support import *  # noqa: F401,F403

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("build_release", os.path.join(_ROOT, "tools", "build_release.py"))
build_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_release)


def test_release_tarball_is_reproducible_and_runtime_only(tmp_path):
    first, sha_first = build_release.build("9.9", str(tmp_path / "a"))
    second, sha_second = build_release.build("9.9", str(tmp_path / "b"))
    assert sha_first == sha_second
    assert open(first, "rb").read() == open(second, "rb").read()
    with tarfile.open(first) as tar:
        names = tar.getnames()
        assert "easymcmulti-9.9/webapp/app.py" in names
        assert "easymcmulti-9.9/requirements.txt" in names
        assert not any("/tests/" in n or "/docs/" in n or "__pycache__" in n for n in names)
        assert all(n.startswith("easymcmulti-9.9/") for n in names)
        assert b"\r\n" not in tar.extractfile("easymcmulti-9.9/webapp/app.py").read()


def test_release_version_is_validated(tmp_path):
    with pytest.raises(SystemExit):
        build_release.build("latest", str(tmp_path))
