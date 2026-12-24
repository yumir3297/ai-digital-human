"""Measure explicitly supplied local synthetic-demo HTTP scenarios.

Run only against an isolated instance and synthetic data. A JSON manifest is a
list of {name, method, path, body?, headers?, expect?, contains?}. Authentication
is obtained using DEMO_ADMIN_PASSWORD and never written to results.
POST scenarios can modify demo state, so inspect the manifest before running.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[math.ceil(len(ordered) * fraction) - 1], 3)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, help='http://127.0.0.1:<isolated port>')
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path, help='new result file outside checkout')
    parser.add_argument('--phase', required=True, choices=('baseline', 'final'))
    parser.add_argument('--sha', required=True, help='full source commit SHA')
    parser.add_argument('--iterations', type=int, default=100)
    parser.add_argument('--warmup', type=int, default=3)
    parser.add_argument('--concurrency', type=int, default=1)
    args = parser.parse_args()
    base = urlsplit(args.base)
    if base.scheme != 'http' or base.hostname != '127.0.0.1' or not base.port or base.path not in ('', '/') or base.query or base.fragment or base.username:
        parser.error('base must be an explicit loopback HTTP origin')
    if len(args.sha) != 40 or any(c not in '0123456789abcdef' for c in args.sha):
        parser.error('full lowercase source SHA required')
    root = Path(__file__).resolve().parents[1]
    output = args.output
    if not output.is_absolute() or output.exists() or output.is_symlink() or root in output.parent.resolve().parents or output.parent.resolve() == root:
        parser.error('output must be a new absolute file outside checkout')
    if os.environ.get('DEMO_SYNTHETIC_CONFIRM') != '1' or not os.environ.get('DEMO_ADMIN_PASSWORD'):
        parser.error('synthetic confirmation and local demo password required')
    if args.iterations < 100 or args.warmup < 1:
        parser.error('require at least 100 iterations and one warmup')
    if not 1 <= args.concurrency <= 16:
        parser.error('concurrency must be between 1 and 16')
    manifest = json.loads(args.manifest.read_text())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    login = urllib.request.Request(args.base.rstrip('/') + '/api/auth/login', data=json.dumps({'password': os.environ['DEMO_ADMIN_PASSWORD']}).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    with opener.open(login, timeout=30) as response:
        token = json.load(response)['token']
    health = urllib.request.Request(args.base.rstrip('/') + '/api/insights/operations/health', headers={'Authorization': 'Bearer ' + token})
    with opener.open(health, timeout=30) as response:
        if json.load(response).get('demo_mode') is not True:
            raise ValueError('target did not confirm isolated demo mode')
    results = []
    for scenario in manifest:
        path = scenario['path']
        if not path.startswith('/') or path.startswith('//') or '\\' in path:
            raise ValueError('scenario path must be relative to the local origin')
        method = scenario.get('method', 'GET').upper()
        if method not in ('GET', 'POST'):
            raise ValueError('only GET and POST supported')
        if args.concurrency > 1 and method != 'GET':
            raise ValueError('concurrent benchmarks support read-only scenarios')
        payload = json.dumps(scenario['body']).encode() if 'body' in scenario else None
        headers = dict(scenario.get('headers', {}))
        if payload is not None:
            headers.setdefault('Content-Type', 'application/json')
        if scenario.get('auth'):
            headers['Authorization'] = 'Bearer ' + token
        timings, errors = [], {}

        def measure(_):
            req = urllib.request.Request(args.base.rstrip('/') + path, data=payload, headers=headers, method=method)
            start = time.perf_counter()
            failure = None
            try:
                with opener.open(req, timeout=30) as response:
                    # Never follow redirects to another origin.
                    if not response.url.startswith(args.base.rstrip('/') + '/'):
                        raise ValueError('redirect left local origin')
                    data = response.read()
                    if response.status != scenario.get('expect', 200):
                        failure = f'http_{response.status}'
                    elif 'contains' in scenario and scenario['contains'].encode() not in data:
                        failure = 'missing_expected_content'
            except urllib.error.HTTPError as exc:
                failure = f'http_{exc.code}'
            except Exception as exc:
                failure = type(exc).__name__
            return round((time.perf_counter() - start) * 1000, 3), failure

        elapsed, failure = measure(0)
        cold = {'ms': elapsed, 'error': failure}
        for index in range(args.warmup):
            measure(index)
        started = time.perf_counter()
        if args.concurrency == 1:
            samples = [measure(index) for index in range(args.iterations)]
        else:
            with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
                samples = list(pool.map(measure, range(args.iterations)))
        requests_per_second = round(args.iterations / (time.perf_counter() - started), 2)
        for elapsed, failure in samples:
            timings.append(elapsed)
            if failure:
                errors[failure] = errors.get(failure, 0) + 1
        results.append({'name': scenario['name'], 'cold': cold, 'warmup': args.warmup,
                        'samples': len(timings), 'p50_ms': round(statistics.median(timings), 3),
                        'p95_ms': percentile(timings, .95), 'errors': errors,
                        'error_rate': sum(errors.values()) / len(timings), 'requests_per_second': requests_per_second})
    with args.output.open('x', encoding='utf-8') as out:
        os.chmod(args.output, 0o600)
        json.dump({'phase': args.phase, 'source_sha': args.sha, 'base': args.base,
                   'concurrency': args.concurrency, 'results': results}, out, ensure_ascii=False, indent=2)
        out.write('\n')
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if any(result['cold']['error'] or result['error_rate'] for result in results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
