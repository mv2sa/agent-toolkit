"""Domain exceptions."""
class LedgerError(Exception):
    pass
class CycleError(LedgerError):
    pass
class ConservationError(LedgerError):
    pass
class IntegrityError(LedgerError):
    pass
class AccessDenied(LedgerError):
    pass
