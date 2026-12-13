from .acl import authorize
from .cache import Cache
from .errors import DocumentNotFound
from .models import Document

class VaultService:
    def __init__(self, storage):
        self.storage = storage
        self.cache = Cache()
    def get(self, principal, tenant_id, doc_id):
        authorize(principal, tenant_id)
        key = (tenant_id, doc_id)
        doc = self.cache.get(key)
        if doc is None:
            doc = self.storage.read(tenant_id, doc_id)
            self.cache.set(key, doc)
        return doc
    def put(self, principal, tenant_id, doc_id, content, metadata=None):
        authorize(principal, tenant_id, write=True)
        try: version = self.get(principal, tenant_id, doc_id).version + 1
        except DocumentNotFound: version = 1
        doc = Document(tenant_id, doc_id, content, metadata or {}, version)
        self.storage.write(doc)
        self.cache.invalidate((tenant_id, doc_id))
        return doc
    def delete(self, principal, tenant_id, doc_id):
        authorize(principal, tenant_id, write=True)
        self.storage.delete(tenant_id, doc_id)
        self.cache.invalidate((tenant_id, doc_id))
