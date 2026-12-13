"""Double-entry journal and recovery."""
from ..core.errors import ConservationError
from ..core.validation import require_id, positive_amount
from .models import Posting, Transaction
class Journal:
    def __init__(self, accounts, wal=None):
        self.accounts = accounts
        self.wal = wal
        self.transactions = []
    def post(self, tenant_id, tx_id, debit_account, credit_account, amount):
        for name, value in (("tenant_id", tenant_id), ("tx_id", tx_id), ("debit_account", debit_account), ("credit_account", credit_account)):
            require_id(value, name)
        amount = positive_amount(amount)
        tx = Transaction(tenant_id, tx_id, (Posting(debit_account, debit=amount), Posting(credit_account, credit=amount)))
        if self.wal is not None:
            self.wal.append({"tenant_id": tenant_id, "tx_id": tx_id, "debit_account": debit_account, "credit_account": credit_account, "amount": amount})
        self._apply(tx)
        return tx
    def _apply(self, tx):
        if sum(p.debit for p in tx.postings) != sum(p.credit for p in tx.postings):
            raise ConservationError("debits and credits differ")
        for posting in tx.postings:
            self.accounts.apply(tx.tenant_id, posting.account_id, posting.debit - posting.credit)
        self.transactions.append(tx)
    def replay_wal(self):
        if self.wal is None:
            return 0
        count = 0
        for record in self.wal.read():
            amount = float(record["amount"])
            tx = Transaction(record["tenant_id"], record["tx_id"], (Posting(record["debit_account"], debit=amount), Posting(record["credit_account"], credit=amount)))
            self._apply(tx)
            count += 1
        return count
