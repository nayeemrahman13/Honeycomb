"""Run with the Modal LLM environment configured. Output includes synthetic test data only."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import sys
import time

from doe_nexus import Nexus
from render import svg_for, svg_for_uncached


def _stat(values, fn, digits, suffix):
    return f'{fn(values):.{digits}f}{suffix}' if values else 'n/a'


def _run_one(client, sample):
    term, excerpt, want, check = sample
    row = dict(term=term, excerpt=excerpt, want=want, check=check)
    for timing in ('seconds', 'repeat_ms'):
        start = time.perf_counter()
        try:
            kind, fields, model = client.lookup(term, excerpt)
            if kind != 'TEXT':
                svg_for(kind, term, fields)
            row.update(kind=kind, items=fields, model=model)
        except Exception as exc:
            # Record the failure honestly and never let one bad case abort the batch.
            row['error'] = type(exc).__name__
            row.pop('kind', None)
            row.pop('items', None)
            row.pop('model', None)
        elapsed = time.perf_counter() - start
        row[timing] = round(elapsed * (1000 if timing == 'repeat_ms' else 1), 4)
        if 'error' in row:
            break
    if 'error' not in row and row.get('kind') != 'TEXT':
        t0 = time.perf_counter()
        try:
            svg_for_uncached(row['kind'], term, row['items'])
        except Exception as exc:
            row['error'] = type(exc).__name__
            row.pop('kind', None)
            row.pop('items', None)
            row.pop('model', None)
            row.pop('svg_us', None)
        else:
            row['svg_us'] = round((time.perf_counter() - t0) * 1e6, 2)
    return row


def _layout_match(row):
    """A row counts as a layout match only when it succeeded and has both kind and want."""
    if not isinstance(row, dict) or row.get('error'):
        return False
    kind = row.get('kind')
    want = row.get('want')
    if not isinstance(kind, str) or not isinstance(want, str):
        return False
    kind = kind.strip()
    want = want.strip()
    return bool(kind) and bool(want) and kind == want


def benchmark(client, samples, max_workers=56, prewarm=True):
    samples = list(samples)
    if not samples:
        return []
    try:
        max_workers = int(max_workers)
    except (TypeError, ValueError, OverflowError):
        max_workers = 1
    workers = max(1, min(max_workers, len(samples)))
    if prewarm:
        client.prewarm(workers)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda s: _run_one(client, s), samples))


def _p50(values, fmt):
    if not values:
        return 'n/a'
    return fmt.format(statistics.median(values))


if __name__ == '__main__':
    samples = json.loads(Path(__file__).with_name('cases.json').read_text(encoding='utf-8'))
    samples += json.loads(Path(__file__).with_name('proof_cases.json').read_text(encoding='utf-8'))
    if len(sys.argv) > 1:
        samples = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    client = Nexus()
    try:
        client.prewarm(min(56, len(samples)))
        t0 = time.perf_counter()
        rows = benchmark(client, samples, max_workers=56, prewarm=False)
        wall = time.perf_counter() - t0
        ok = sum(1 for r in rows if 'error' not in r)
        matches = sum(1 for r in rows if _layout_match(r))
        secs = [r['seconds'] for r in rows if 'seconds' in r]
        reps = [r['repeat_ms'] for r in rows if 'repeat_ms' in r]
        svgs = [r['svg_us'] for r in rows if 'svg_us' in r]
        print(json.dumps(rows, ensure_ascii=False, indent=2), flush=True)
        print(
            f'wall={wall:.3f}s | ok={ok}/{len(rows)} | layout={matches}/{len(rows)} | '
            f'cold p50={_stat(secs, statistics.median, 3, "s")} max={_stat(secs, max, 3, "s")} | '
            f'repeat_ms p50={_stat(reps, statistics.median, 4, "ms")} | '
            f'svg_uncached p50={_stat(svgs, statistics.median, 1, "us")}',
            file=sys.stderr,
        )
    finally:
        client.close()
