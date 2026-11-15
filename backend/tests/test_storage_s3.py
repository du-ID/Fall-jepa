"""对象存储后端：S3 预签名/head/删除/摘要，以及本地签名回归。"""
import hashlib

import pytest

from app import storage
from app.config import settings


class FakeBody:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data

    def iter_chunks(self, chunk_size=1024 * 1024):
        for index in range(0, len(self._data), chunk_size):
            yield self._data[index:index + chunk_size]


class FakeS3:
    def __init__(self):
        self.presign = []
        self.deleted = []
        self.objects = {}

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presign.append((operation, Params, ExpiresIn))
        return f"https://s3.example/{Params['Key']}?sig=1"

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise KeyError(Key)
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, Bucket, Key):
        return {"Body": FakeBody(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)


@pytest.fixture()
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(settings, "storage_backend", "s3")
    monkeypatch.setattr(settings, "s3_bucket", "bucket-1")
    monkeypatch.setattr(settings, "s3_endpoint_url", "https://obs.example")
    monkeypatch.setattr(storage, "_client", lambda: fake)
    yield fake


def test_upload_target_presign(s3):
    target = storage.issue_upload_target(
        "rec-1", "recordings/e1/rec-1.mp4", "video/mp4", 900
    )
    assert target["kind"] == "s3"
    assert target["method"] == "PUT"
    assert target["headers"] == {"Content-Type": "video/mp4"}
    assert target["url"].startswith("https://s3.example/")
    assert target["token"] is None

    operation, params, expires = s3.presign[0]
    assert operation == "put_object"
    assert params == {
        "Bucket": "bucket-1",
        "Key": "recordings/e1/rec-1.mp4",
        "ContentType": "video/mp4",
    }
    assert expires == 900


def test_playback_target_presign(s3):
    target = storage.issue_playback_target("rec-1", "recordings/e1/rec-1.mp4", 300)
    assert target["kind"] == "s3"
    assert target["token"] is None

    operation, params, expires = s3.presign[0]
    assert operation == "get_object"
    assert params["Bucket"] == "bucket-1"
    assert expires == 300


def test_object_exists_and_meta(s3):
    content = b"video-bytes"
    s3.objects["recordings/e1/rec-1.mp4"] = content

    assert storage.object_exists("recordings/e1/rec-1.mp4") is True
    assert storage.object_exists("recordings/e1/missing.mp4") is False

    size, digest = storage.file_meta("recordings/e1/rec-1.mp4")
    assert size == len(content)
    assert digest == hashlib.sha256(content).hexdigest()


def test_remove_object(s3):
    storage.remove_object("recordings/e1/rec-1.mp4")
    assert s3.deleted == ["recordings/e1/rec-1.mp4"]


def test_local_mode_still_uses_signed_token(monkeypatch):
    monkeypatch.setattr(settings, "storage_backend", "local")
    target = storage.issue_upload_target(
        "rec-2", "recordings/e2/rec-2.mp4", "video/mp4", 60
    )
    assert target["kind"] == "local"
    assert target["url"] is None
    assert target["token"]
    assert storage.verify_token(target["token"], "upload") == "rec-2"