import json
from pathlib import Path

from engine.contracts import parse_openapi_contract
from engine.page_spec import build_page_spec
from .samples import sample_documents
from .vue_project import render_vue_project_files, write_vue_project

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "artifacts/documents-b-split/package-lock.json"


def document_spec(layout: str) -> dict:
    contract = json.loads((ROOT / "examples/documents/documents.openapi.json").read_text(encoding="utf-8"))
    mapping = json.loads((ROOT / "examples/documents/page-mapping.json").read_text(encoding="utf-8"))
    return build_page_spec(parse_openapi_contract(contract), mapping, layout=layout)


def document_files(spec: dict) -> dict[str, str]:
    files = render_vue_project_files(spec)
    files["documents.json"] = json.dumps(sample_documents(), ensure_ascii=False, indent=2) + "\n"
    files["package-lock.json"] = LOCK.read_text(encoding="utf-8")
    return files
