"""Generate reproducible standalone document management previews."""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

from . import document_files, document_spec

LAYOUTS = {"b": ("documents-b-split", "split"), "a": ("documents-a-table", "table-drawer")}


def project_files(layout: str) -> dict[str, str]:
    return document_files(document_spec(layout))


def write_archive(destination: Path, files: dict[str, str]) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 17, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name].encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 B 主线或 A/B 对照预览工程及源码 ZIP")
    parser.add_argument("--output", type=Path, default=Path("m1-export"))
    parser.add_argument("--layout", choices=("b", "a", "both"), default="b")
    args = parser.parse_args()
    selected = LAYOUTS.items() if args.layout == "both" else [(args.layout, LAYOUTS[args.layout])]
    outputs = [(key, name, layout, args.output / name) for key, (name, layout) in selected]
    targets = [path / relative for _, _, _, path in outputs for relative in project_files("split")] + [
        args.output / f"{name}.zip" for _, name, _, _ in outputs
    ]
    # Refuse collisions before writing anything; caller owns any existing destination files.
    if any(target.exists() for target in targets):
        print("输出路径已存在；请选择新的空目录。", file=sys.stderr)
        return 2
    args.output.mkdir(parents=True, exist_ok=True)
    for _, name, layout, path in outputs:
        files = project_files(layout)
        for relative, content in files.items():
            target = path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        write_archive(args.output / f"{name}.zip", files)
        print(f"已生成 {path} 和 {args.output / (name + '.zip')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
