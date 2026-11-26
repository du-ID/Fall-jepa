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
        archive = bundle({"B41_clip.onnx": b"clip fixture", "B41_head.onnx": b"head fixture"})
        metadata = dict(model_version="1.4.0", artifact_url="https://example.test/model.zip",
                        sha256=sha256(archive).hexdigest(), size_bytes=len(archive), min_edge_version="1.0.0")
        with TemporaryDirectory(dir=Path("edge/.build").resolve(), ignore_cleanup_errors=True) as temp:
            root = Path(temp)
            previous = (root / "original", "ICT-v1.0-B41_HEAD")
            updates = ModelUpdates(root / "ota", *previous)
            read = []

            def check(path, version):
                read.append((path / "B41_head.onnx").read_bytes())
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

    @staticmethod
    def fail_model():
        raise RuntimeError("model load failed")
