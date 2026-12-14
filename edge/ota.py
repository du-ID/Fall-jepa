from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile

import requests

from . import VERSION
from .config import write_json

REQUIRED_FILES = {"F42_clip.onnx", "person_ssdlite320.pth"}
FILES = REQUIRED_FILES | {"F42_head.onnx"}
MAX_BYTES = 512 * 1024 * 1024


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,6}\.\d{1,6}\.\d{1,6}", value):
        raise ValueError("版本须为 X.Y.Z")
    return tuple(map(int, value.split(".")))


class ModelUpdates:
    def __init__(self, root: Path, base_dir, base_version):
        self.root = root
        self.pointer = root / "current.json"
        self.base = (base_dir, base_version)

    @staticmethod
    def valid_directory(directory):
        directory = Path(directory)
        detector = directory / "person_ssdlite320.pth"
        adjacent = directory.parent / "weights" / "person_ssdlite320.pth"
        return (directory / "F42_clip.onnx").is_file() and (detector.is_file() or adjacent.is_file())

    def current(self):
        try:
            record = json.loads(self.pointer.read_text(encoding="utf-8"))
            version = record["model_version"]
            version_tuple(version)
            directory = self.root / version
            if self.valid_directory(directory):
                return directory, version
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if not self.valid_directory(self.base[0]):
            raise FileNotFoundError("F42 模型目录缺少 F42_clip.onnx 或 person_ssdlite320.pth")
        return self.base

    def rollback(self, directory, version):
        if not self.valid_directory(directory):
            raise ValueError("只能回退到完整的 F42 模型目录")
        if (directory, version) == self.base:
            self.pointer.unlink(missing_ok=True)
        else:
            version_tuple(version)
            write_json(self.pointer, {"model_version": version})

    def install(self, payload, check):
        version = payload["model_version"]
        candidate = version_tuple(version)
        current = self.current()
        if re.fullmatch(r"\d+\.\d+\.\d+", current[1]) and candidate <= version_tuple(current[1]):
            raise ValueError("升级版本须高于当前模型")
        if version_tuple(payload.get("min_edge_version", "0.0.0")) > version_tuple(VERSION):
            raise ValueError("模型要求更新的 Edge 版本")
        expected = payload["sha256"]
        if not isinstance(expected, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise ValueError("SHA256 格式错误")
        size = payload.get("size_bytes")
        if size is not None and (type(size) is not int or not 0 < size <= MAX_BYTES):
            raise ValueError("模型包大小超出限制")
        url = urlsplit(payload["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("模型下载需使用 HTTPS")
        self.root.mkdir(parents=True, exist_ok=True)
        destination = self.root / version
        with TemporaryDirectory(dir=self.root, prefix="staging-") as staging:
            staging = Path(staging)
            archive = staging / "model.zip"
            extracted = staging / "model"
            extracted.mkdir()
            digest, downloaded = hashlib.sha256(), 0
            try:
                with requests.get(payload["url"], stream=True, timeout=(5, 30), allow_redirects=False) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"模型下载失败（HTTP {response.status_code}）")
                    with archive.open("wb") as output:
                        for chunk in response.iter_content(1024 * 1024):
                            downloaded += len(chunk)
                            if downloaded > MAX_BYTES or (size is not None and downloaded > size):
                                raise ValueError("模型包大小超出限制")
                            output.write(chunk)
                            digest.update(chunk)
            except requests.RequestException:
                raise RuntimeError("模型 HTTPS 下载失败") from None
            if digest.hexdigest() != expected.lower() or (size is not None and size != downloaded):
                raise ValueError("模型包 SHA256 或大小校验失败")
            with ZipFile(archive) as bundle:
                members = bundle.infolist()
                names = {item.filename for item in members}
                if (len(members) != len(names) or not REQUIRED_FILES <= names or not names <= FILES):
                    raise ValueError("模型包根目录须含 F42_clip.onnx、person_ssdlite320.pth，可选 F42_head.onnx")
                if any(item.file_size <= 0 for item in members) or sum(item.file_size for item in members) > MAX_BYTES:
                    raise ValueError("解包模型过大或为空")
                for item in members:
                    with bundle.open(item) as source, (extracted / item.filename).open("wb") as output:
                        shutil.copyfileobj(source, output)
            check(extracted, version)
            if destination.exists():
                # Failed prior installs may have left an inactive version directory.
                retired = staging / "inactive"
                os.replace(destination, retired)
            os.replace(extracted, destination)
            write_json(self.pointer, {"model_version": version})
        return destination, version, current
