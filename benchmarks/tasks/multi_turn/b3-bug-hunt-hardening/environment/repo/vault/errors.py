class VaultError(Exception):
    """Base class for expected vault failures."""

class AccessDenied(VaultError): pass
class DocumentNotFound(VaultError): pass
class IntegrityError(VaultError): pass
class ValidationError(VaultError): pass
