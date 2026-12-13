import argparse
import json
from dataclasses import asdict
from packages.api import ApiHandler
from packages.storage import JobStore
from packages.worker import WorkerPool

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default='jobs.sqlite')
    sub = parser.add_subparsers(dest='command', required=True)
    submit = sub.add_parser('submit'); submit.add_argument('payload')
    for name in ('get', 'cancel'):
        sub.add_parser(name).add_argument('id')
    sub.add_parser('list')
    sub.add_parser('run-worker')
    args = parser.parse_args(argv)
    store = JobStore(args.db); api = ApiHandler(store)
    if args.command == 'run-worker':
        WorkerPool(store, lambda job: None).run_once(); return
    if args.command == 'submit': result = api.create(args.payload)
    elif args.command == 'list': result = api.list()
    else: result = getattr(api, args.command)(args.id)
    print(json.dumps([asdict(x) for x in result] if isinstance(result, list) else asdict(result)))

if __name__ == '__main__': main()
