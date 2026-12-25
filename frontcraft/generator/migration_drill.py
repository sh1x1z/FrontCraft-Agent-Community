"""Build the independent second-contract migration acceptance export."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

from engine.ticket_presentation import TICKET_DISPLAY_DEFAULTS
from engine.trusted_ticket import FIXTURE, ticket_spec
from engine.natural_language_spec import validate_ticket_page_spec
from generator.vue_project import render_vue_project_files

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "artifacts" / "documents-b-split" / "package-lock.json"
DATA_NAME = "tickets.json"


def project_files() -> dict[str, str]:
    return ticket_project_files(ticket_spec())


def ticket_project_files(spec: dict) -> dict[str, str]:
    if not validate_ticket_page_spec(spec):
        raise ValueError("仅支持受信合成工单 B 页面规格")
    records = json.loads((FIXTURE / DATA_NAME).read_text(encoding="utf-8-sig"))
    # Rebuild from the canonical key order because SQLite JSON reads are sorted.
    canonical = ticket_spec()
    canonical["page"].update(spec["page"])
    if "presentation" in spec:
        canonical["presentation"] = {field: spec["presentation"][field] for field in TICKET_DISPLAY_DEFAULTS
                                     if field in spec["presentation"]}
    files = render_vue_project_files(canonical, data_file=DATA_NAME)
    files[DATA_NAME] = json.dumps(records, ensure_ascii=False, indent=2) + "\n"
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    package_name = f"frontcraft-{spec['pageId']}-page"
    lock["name"] = package_name
    lock["packages"][""]["name"] = package_name
    files["package-lock.json"] = json.dumps(lock, ensure_ascii=False, indent=2) + "\n"
    return files


def ticket_project_hash(files: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def write_archive(destination: Path, files: dict[str, str]) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 18, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name].encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main() -> int:
    parser = argparse.ArgumentParser(description="导出未内置合成工单契约的独立验收工程")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    destination = args.output
    folder = destination / "tickets"
    archive = destination / "tickets.zip"
    files = project_files()
    if destination.exists() and (folder.exists() or archive.exists()):
        print("输出路径已存在；请选择新的空目录。", file=sys.stderr)
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    write_archive(archive, files)
    print(f"已生成 {folder} 和 {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
