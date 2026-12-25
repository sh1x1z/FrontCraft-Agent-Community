"""Trusted synthetic inputs shared by the T15 drill and workbench delivery."""

import json
from pathlib import Path

from engine.contracts import parse_openapi_contract
from engine.page_spec import build_page_spec

FIXTURE = Path(__file__).resolve().parents[1] / 'examples' / 'tickets'


def ticket_inputs():
    document = json.loads((FIXTURE / 'tickets.openapi.json').read_text(encoding='utf-8-sig'))
    mapping = json.loads((FIXTURE / 'page-mapping.json').read_text(encoding='utf-8-sig'))
    return document, mapping


def ticket_spec():
    document, mapping = ticket_inputs()
    return build_page_spec(parse_openapi_contract(document), mapping)
