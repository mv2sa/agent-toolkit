import argparse
import json
from dataclasses import asdict
from .errors import VaultError
from .models import Principal
from .service import VaultService
from .storage import Storage

def main(argv=None):
    p = argparse.ArgumentParser(prog="vault")
    p.add_argument("--root", required=True)
    p.add_argument("--tenant", required=True)
    p.add_argument("--actor", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    get = sub.add_parser("get"); get.add_argument("doc_id")
    put = sub.add_parser("put"); put.add_argument("doc_id"); put.add_argument("content"); put.add_argument("--metadata", default="{}")
    delete = sub.add_parser("delete"); delete.add_argument("doc_id")
    a = p.parse_args(argv)
    service = VaultService(Storage(a.root)); principal = Principal(a.tenant, a.actor)
    try:
        if a.command == "get": result = service.get(principal, a.tenant, a.doc_id)
        elif a.command == "put": result = service.put(principal, a.tenant, a.doc_id, a.content, json.loads(a.metadata))
        else: service.delete(principal, a.tenant, a.doc_id); return 0
        print(json.dumps(asdict(result), ensure_ascii=False)); return 0
    except VaultError as exc:
        print(str(exc)); return 1

if __name__ == "__main__": raise SystemExit(main())
