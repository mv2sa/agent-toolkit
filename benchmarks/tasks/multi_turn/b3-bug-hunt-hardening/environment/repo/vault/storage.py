import json
from dataclasses import asdict
from pathlib import Path
from .codec import checksum, normalize
from .errors import DocumentNotFound, IntegrityError
from .models import Document

class Storage:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
    def path(self, tenant_id, doc_id):
        return self.root / tenant_id / (doc_id + ".json")
    def read(self, tenant_id, doc_id):
        path = self.path(tenant_id, doc_id)
        try: envelope = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError: raise DocumentNotFound(doc_id) from None
        data = envelope["document"]
        if checksum(data) != envelope["checksum"]: raise IntegrityError("checksum mismatch")
        return Document(**data)
    def write(self, doc):
        path = self.path(doc.tenant_id, doc.doc_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = asdict(doc)
        envelope = {"document": normalize(raw), "checksum": checksum(raw)}
        path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
    def delete(self, tenant_id, doc_id):
        try: self.path(tenant_id, doc_id).unlink()
        except FileNotFoundError: raise DocumentNotFound(doc_id) from None
