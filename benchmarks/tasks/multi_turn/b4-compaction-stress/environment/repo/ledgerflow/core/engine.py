"""Facade for ledger operations."""
from ..accounts.store import AccountStore
from ..journal.journal import Journal
class LedgerEngine:
    def __init__(self, wal=None):
        self.accounts = AccountStore()
        self.journal = Journal(self.accounts, wal)
    def post(self, tenant_id, tx_id, debit_account, credit_account, amount):
        return self.journal.post(tenant_id, tx_id, debit_account, credit_account, amount)
    def balance(self, tenant_id, account_id):
        return self.accounts.balance(tenant_id, account_id)
    def recover(self):
        return self.journal.replay_wal()
