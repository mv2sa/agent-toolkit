"""Command line entry point."""
import argparse
import json
from ..core.engine import LedgerEngine
from ..wal.log import WriteAheadLog
def main(argv=None):
    parser = argparse.ArgumentParser(prog="ledgerflow")
    sub = parser.add_subparsers(dest="command", required=True)
    post = sub.add_parser("post", help="post a balanced transfer")
    post.add_argument("--tenant", required=True)
    post.add_argument("--tx-id", required=True)
    post.add_argument("--debit", required=True)
    post.add_argument("--credit", required=True)
    post.add_argument("--amount", required=True)
    post.add_argument("--wal", help="append transaction to this WAL path")
    args = parser.parse_args(argv)
    engine = LedgerEngine(WriteAheadLog(args.wal) if args.wal else None)
    engine.post(args.tenant, args.tx_id, args.debit, args.credit, args.amount)
    print(json.dumps(engine.accounts.snapshot(args.tenant), sort_keys=True))
    return 0
