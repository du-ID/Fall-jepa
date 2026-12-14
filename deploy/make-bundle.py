"""生成可迁移部署包：core（源码+配置模板）/ models（Edge 算法包）/ apk（Android 调试包）。

默认只出 core；需要 Edge 源码运行加 --models，需要 Android 演示加 --apk。
包输出到仓库外，含 MANIFEST.txt（commit、时间、文件数、逐文件 SHA256）。
"""
import argparse
import hashlib
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = Path("E:/Android/deliver/bundles")
MODEL_FILES = [
    "Fall-JEPA-designed for ICT-v1.0-powered by V4.1/models/F42_clip.onnx",
    "Fall-JEPA-designed for ICT-v1.0-powered by V4.1/models/F42_head.onnx",
    "Fall-JEPA-designed for ICT-v1.0-powered by V4.1/weights/F42_head.pt",
    "Fall-JEPA-designed for ICT-v1.0-powered by V4.1/weights/person_ssdlite320.pth",
]
DIST_ROOTS = ["pc_manager/dist", "edge/dist"]
APK_FILE = "mobile/android/app/build/outputs/apk/debug/app-debug.apk"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8")


def tracked_files() -> list[str]:
    return [line for line in git("ls-files").splitlines() if line.strip()]


def add_dirs(zf: zipfile.ZipFile, files: list[str]) -> int:
    dirs = set()
    for name in files:
        for parent in PurePosixPath(name).parents:
            if str(parent) != ".":
                dirs.add(str(parent) + "/")
    for folder in sorted(dirs):
        zf.writestr(zipfile.ZipInfo(folder), b"")
    return len(dirs)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(target: Path, head: str, stamp: str, entries: list[tuple[str, str, int]]) -> None:
    lines = [
        "Fall-JEPA 部署包清单",
        f"commit: {head}",
        f"generated_at: {stamp}",
        f"file_count: {len(entries)}",
        "",
        "sha256                                                          bytes  path",
    ]
    for digest, name, size in entries:
        lines.append(f"{digest}  {size:>9d}  {name}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_zip(out: Path, head: str, stamp: str, files: list[str], extra: dict[str, Path]) -> tuple[int, int]:
    entries = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        dirs = add_dirs(zf, files)
        for name in sorted(files):
            path = ROOT / name
            if not path.is_file():
                continue
            zf.write(path, name)
            entries.append((sha256_of(path), name, path.stat().st_size))
        for arcname, path in extra.items():
            if path.is_file():
                zf.write(path, arcname)
                entries.append((sha256_of(path), arcname, path.stat().st_size))
        manifest = out.with_suffix(".MANIFEST.txt")
        write_manifest(manifest, head, stamp, entries)
        zf.write(manifest, "MANIFEST.txt")
    with zipfile.ZipFile(out) as zf:
        return len(zf.namelist()), dirs


def build_tree_zip(out: Path, head: str, stamp: str, roots: list[str], level: int = 6) -> int:
    entries = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=level) as zf:
        for root in roots:
            for path in sorted((ROOT / root).rglob("*")):
                if not path.is_file():
                    continue
                arcname = path.relative_to(ROOT).as_posix()
                zf.write(path, arcname)
                entries.append((sha256_of(path), arcname, path.stat().st_size))
        manifest = out.with_suffix(".MANIFEST.txt")
        write_manifest(manifest, head, stamp, entries)
        zf.write(manifest, "MANIFEST.txt")
    with zipfile.ZipFile(out) as zf:
        return len(zf.namelist())


def report(label: str, path: Path, count: int, dirs: int) -> None:
    print(f"{label:8s} {path.name:52s} entries={count:4d} dirs={dirs:3d} size={path.stat().st_size / 1048576:.1f}MB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录（仓库外）")
    parser.add_argument("--models", action="store_true", help="额外打包 ICT 模型与权重（约 171MB）")
    parser.add_argument("--apk", action="store_true", help="额外打包 Android 调试 APK")
    parser.add_argument("--dist", action="store_true", help="额外打包 PC/Edge 客户端 dist 产物（约 850MB）")
    parser.add_argument("--skip-core", action="store_true", help="跳过 core 包，只出 models/apk")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    head = git("rev-parse", "--short", "HEAD")

    if not args.skip_core:
        files = tracked_files()
        path = out_dir / f"Fall-JEPA-deploy-core-{stamp}.zip"
        count, dirs = build_zip(path, head, stamp, files, {})
        report("core", path, count, dirs)

    if args.models:
        missing = [name for name in MODEL_FILES if not (ROOT / name).is_file()]
        if missing:
            raise SystemExit(f"缺少模型文件：{', '.join(missing)}")
        path = out_dir / f"Fall-JEPA-deploy-models-{stamp}.zip"
        count, dirs = build_zip(path, head, stamp, [], {name: ROOT / name for name in MODEL_FILES})
        report("models", path, count, dirs)

    if args.apk:
        apk = ROOT / APK_FILE
        if not apk.is_file():
            raise SystemExit(f"缺少 APK：{apk}（先 cd mobile/android && ./gradlew assembleDebug）")
        path = out_dir / f"Fall-JEPA-deploy-apk-{stamp}.zip"
        count, dirs = build_zip(path, head, stamp, [], {"app-debug.apk": apk})
        report("apk", path, count, dirs)

    if args.dist:
        missing = [root for root in DIST_ROOTS if not (ROOT / root).is_dir()]
        if missing:
            raise SystemExit(f"缺少客户端产物目录：{', '.join(missing)}")
        path = out_dir / f"Fall-JEPA-deploy-clients-{stamp}.zip"
        count = build_tree_zip(path, head, stamp, DIST_ROOTS)
        report("clients", path, count, 0)


if __name__ == "__main__":
    main()