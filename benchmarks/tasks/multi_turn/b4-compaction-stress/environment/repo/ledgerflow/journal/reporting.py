def totals(transactions):
    return (sum(p.debit for tx in transactions for p in tx.postings), sum(p.credit for tx in transactions for p in tx.postings))
