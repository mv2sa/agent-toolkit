"""A small filesystem-backed multi-tenant document vault."""
from .models import Principal, Document
from .service import VaultService
from .storage import Storage
