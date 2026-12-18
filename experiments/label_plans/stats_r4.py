#!/usr/bin/env python3
"""Statistics for the R4 real runs: subsets, sign test, Wilcoxon signed-rank on log search-time ratios,
geometric means, and offline-vs-real agreement. Usage: stats_r4.py"""
import json, collections, math
O = '/home/gregor/data/claude-jobs/abf93c5f/orders'; L = O + '/lab'

def load(path):
    R = collections.defaultdict(dict)
    for l in open(path):
        r = json.loads(l); R[r['order']][r['task']] = r
    return R

def sign_p(b, w):
    n = b + w
    if n == 0: return 1.0
    k = min(b, w)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)

def wilcoxon(x):
    x = [v for v in x if v != 0]
    n = len(x)
    if n == 0: return 0, 1.0
    ranks = sorted(range(n), key=lambda i: abs(x[i]))
    r = [0.0] * n; i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(x[ranks[j + 1]]) == abs(x[ranks[i]]): j += 1
        for k in range(i, j + 1): r[ranks[k]] = (i + j) / 2 + 1
        i = j + 1
    wp = sum(r[i] for i in range(n) if x[i] > 0)
    mu = n * (n + 1) / 4; sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = (wp - mu) / sd
    p = math.erfc(abs(z) / math.sqrt(2))
    return z, p

def compare(A, B, tasks, label):
    com = [t for t in tasks if t in A and t in B and A[t]['horizon'] is not None and B[t]['horizon'] is not None]
    b = sum(A[t]['horizon'] < B[t]['horizon'] for t in com); w = sum(A[t]['horizon'] > B[t]['horizon'] for t in com)
    hA = sum(A[t]['horizon'] for t in com); hB = sum(B[t]['horizon'] for t in com)
    lr = [math.log(max(A[t]['search_time'], 0.01) / max(B[t]['search_time'], 0.01)) for t in com
          if max(A[t]['search_time'], B[t]['search_time']) >= 1.0]
    gm = math.exp(sum(lr) / len(lr)) if lr else float('nan')
    z, p = wilcoxon(lr)
    sA = sum(1 for t in tasks if t in A and A[t]['horizon'] is not None); sB = sum(1 for t in tasks if t in B and B[t]['horizon'] is not None)
    print(f"{label:40s} n={len(com):3d} solved {sA}/{sB} H {hA}/{hB} ({100*(hA-hB)/hB:+.1f}%) b/w {b}/{w} sign p={sign_p(b,w):.3g}  "
          f"time geo-ratio {gm:.3f} (n={len(lr)}, Wilcoxon p={p:.3g})")

if __name__ == '__main__':
    R = load(f'{L}/real/results.jsonl')
    for k, v in load(f'{L}/real2/results.jsonl').items(): R[k] = v
    dev = [l.strip() for l in open(f'{O}/dev_tasks.txt') if l.strip()]
    gap = set(l.strip() for l in open(f'{O}/gap_tasks.txt'))
    rnd = [t for t in dev if t not in gap]
    for name, ts in [('all', dev), ('random200', rnd), ('gap376', [t for t in dev if t in gap])]:
        print('==', name, len(ts))
        compare(R['cpp_100k_reach'], R['gc2d'], ts, 'cpp_100k_reach vs gc2d')
        compare(R['v1_stepopt'], R['py_100k_reach'], ts, 'v1_stepopt vs py_100k_reach')
        compare(R['cpp_stepopt'], R['cpp_100k_reach'], ts, 'cpp_stepopt vs cpp_100k_reach')
    for rule, path, base in [('crit', 'real_copies_crit', 'py_100k_reach'), ('all', 'real_copies_all', 'py_100k_reach'),
                             ('crit on stepopt', 'real_copystep_crit', 'v1_stepopt'), ('all on stepopt', 'real_copystep_all', 'v1_stepopt')]:
        C = list(load(f'{L}/{path}/results.jsonl').values())[0]
        for name, ts in [('all', dev), ('random200', rnd)]:
            compare(C, R[base], ts, f'copies {rule} ({name})')
