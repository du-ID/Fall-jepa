from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from edge.ota import ModelUpdates


def bundle(files):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for filename, data in files.items():
            archive.writestr(filename, data)
    return output.getvalue()


class Response:
    status_code = 200

    def __init__(self, archive):
        self.archive = archive

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, chunk_size):
        yield self.archive


class ModelUpdateTest(TestCase):
    def test_verified_install_rejection_and_rollback(self):
        archive = bundle({"F42_clip.onnx": b"clip fixture", "person_ssdlite320.pth": b"detector fixture",
                          "F42_head.onnx": b"head fixture"})
        metadata = dict(model_version="1.4.0", url="https://example.test/model.zip",
                        sha256=sha256(archive).hexdigest(), size_bytes=len(archive), min_edge_version="1.0.0")
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            previous = self.base(root)
            updates = ModelUpdates(root / "ota", *previous)
            read = []

            def check(path, version):
                read.append((path / "F42_head.onnx").read_bytes())
                self.assertEqual((path / "person_ssdlite320.pth").read_bytes(), b"detector fixture")
                self.assertEqual(version, "1.4.0")

            with patch("edge.ota.requests.get", return_value=Response(archive)):
                with self.assertRaisesRegex(ValueError, "SHA256"):
                    updates.install({**metadata, "sha256": "0" * 64}, check)
                self.assertEqual(updates.current(), previous)
                self.assertEqual(read, [])
                with self.assertRaisesRegex(RuntimeError, "model load"):
                    updates.install(metadata, lambda *_: self.fail_model())
                self.assertEqual(updates.current(), previous)
                directory, version, backup = updates.install(metadata, check)
            self.assertEqual(backup, previous)
            self.assertEqual(updates.current(), (directory, version))
            self.assertEqual(read, [b"head fixture"])
            updates.rollback(*backup)
            self.assertEqual(updates.current(), previous)

    def test_clip_and_detector_install_without_offline_head(self):
        archive = bundle({"F42_clip.onnx": b"clip fixture", "person_ssdlite320.pth": b"detector fixture"})
        metadata = dict(model_version="1.4.0", url="https://example.test/model.zip",
                        sha256=sha256(archive).hexdigest(), size_bytes=len(archive))
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            updates = ModelUpdates(root / "ota", *self.base(root))
            with patch("edge.ota.requests.get", return_value=Response(archive)):
                directory, version, _ = updates.install(metadata, lambda *_: None)
            self.assertFalse((directory / "F42_head.onnx").exists())
            self.assertEqual(updates.current(), (directory, version))

    def test_rejects_legacy_and_incomplete_or_extra_files(self):
        cases = [
            {"B41_clip.onnx": b"old clip", "B41_head.onnx": b"old head"},
            {"F42_clip.onnx": b"clip", "F42_head.onnx": b"head"},
            {"F42_clip.onnx": b"clip", "person_ssdlite320.pth": b"detector", "extra.txt": b"extra"},
        ]
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            previous = self.base(root)
            updates = ModelUpdates(root / "ota", *previous)
            for files in cases:
                with self.subTest(files=list(files)):
                    archive = bundle(files)
                    metadata = dict(model_version="1.4.0", url="https://example.test/model.zip",
                                    sha256=sha256(archive).hexdigest(), size_bytes=len(archive))
                    with patch("edge.ota.requests.get", return_value=Response(archive)):
                        with self.assertRaisesRegex(ValueError, "F42_clip"):
                            updates.install(metadata, lambda *_: self.fail("invalid bundle reached model validation"))
                    self.assertEqual(updates.current(), previous)

    def test_only_f42_is_available_for_current_and_rollback(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            previous = self.base(root)
            updates = ModelUpdates(root / "ota", *previous)
            legacy = updates.root / "1.4.0"
            legacy.mkdir(parents=True)
            (legacy / "B41_clip.onnx").write_bytes(b"old clip")
            (legacy / "B41_head.onnx").write_bytes(b"old head")
            updates.pointer.write_text('{"model_version":"1.4.0"}', encoding="utf-8")
            self.assertEqual(updates.current(), previous)
            with self.assertRaisesRegex(ValueError, "F42"):
                updates.rollback(legacy, "1.4.0")
            (previous[0] / "person_ssdlite320.pth").unlink()
            with self.assertRaisesRegex(FileNotFoundError, "F42"):
                updates.current()

    def test_preserves_update_metadata_checks(self):
        metadata = dict(model_version="1.4.0", url="https://example.test/model.zip", sha256="a" * 64)
        invalid = [
            {"model_version": "../1.4.0"}, {"url": "http://example.test/model.zip"},
            {"url": "https://user:password@example.test/model.zip"},
            {"sha256": "invalid"}, {"size_bytes": 0}, {"min_edge_version": "999999.0.0"},
        ]
        with TemporaryDirectory(dir=Path(__file__).resolve().parent, ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            updates = ModelUpdates(root / "ota", *self.base(root))
            with patch("edge.ota.requests.get") as download:
                for changes in invalid:
                    with self.subTest(changes=changes), self.assertRaises(ValueError):
                        updates.install({**metadata, **changes}, lambda *_: None)
                download.assert_not_called()

    @staticmethod
    def base(root):
        directory = root / "original"
        directory.mkdir()
        (directory / "F42_clip.onnx").write_bytes(b"base clip")
        (directory / "person_ssdlite320.pth").write_bytes(b"base detector")
        return directory, "ICT-v1.0-F42_COMBO_LAST"

    @staticmethod
    def fail_model():
        raise RuntimeError("model load failed")
