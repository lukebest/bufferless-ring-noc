#!/usr/bin/env python3
"""Collective communication schedule generator for the 2x2 reticle harness (WP3).

One CSV row per transfer:  id,src,dst,chunk_lo,chunk_hi,bytes,op,deps,pace_k,pace_phase
  src/dst   global core id g = 48*reticle + 8*row + col  (reticle = 2*R + C)
  chunk_*   half-open logical chunk range moved by the transfer (see header lines)
  op        copy | reduce   (reduce = dst combines into its accumulator: reduce-unit time is charged)
  deps      ';'-separated transfer ids that must be complete before this one starts
  pace_*    the executor sends a flit of this transfer only in cycles with cycle % pace_k == pace_phase
Header lines start with '#':  '#meta k=v ...',  '#slot v0,...,v191' (gather/allgather: slot of each core, chunk c
holds the data of the core whose slot is c),  '#phase name lo hi' (transfer id range, for the timeline).

Dependencies are derived automatically from program order: a send of chunk range [lo,hi) from core X depends on every
transfer into X that overlaps [lo,hi) and was generated earlier (steps that must not see each other, e.g. the two
directions of an exchange, are generated between begin()/end(), so their arrivals only become visible afterwards).
The generator replays the schedule functionally (check()) with the same semantics as the C++ executor (V4).

Algorithms (--algo), per op:
  flat_ring   allreduce/allgather: ring over the 192-core snake (row 0 left->right, row 1 right->left, ...).
              allreduce = reduce-scatter (n-1 steps, shard (i-t) goes i->i+1) + allgather (n-1 steps). Rooted ops: chain along
              the snake starting at the root (pipelined by chunk).
  hier_tree   binary trees: 8 cores of each row -> core at the leader column, 6 row leaders of that column -> reticle
              leader (local row lr, col lc), then the 4 leaders over D2D (X pair, then Y pair) and the mirror broadcast down.
              allreduce/allgather exchange between leaders (both directions) instead of reduce+broadcast.
  2d_rs_ag    ring aware 2D: reduce-scatter along each row ring (8), then each column ring (6), then halving over the 2x2
              reticles (X then Y), then allgather back in reverse.  allgather: ring AG rows, cols, then X/Y exchange.
              Rooted ops: chains along the H ring then the V ring (pipelined) and a chain across reticles.
  rd_2d       recursive halving/doubling per dimension: 8 -> 3 steps (partner c^1,c^2,c^4), 6 -> fold ranks 4,5 into 3,0,
              2 steps on ranks 0..3, unfold; reticle dimension 2 steps (X, Y). Rooted ops: binomial trees per dimension.
  one_shot_row  allreduce/allgather: every core sends its data to all 7 row peers (reduce locally), then to the 5 column
              peers, then to the 3 other reticles' corresponding cores: 3 steps.  Rooted ops: star trees (fan-in/out 7/5/3).

Pacing (pace_k, pace_phase), computed offline per step label (the transfers generated under one label are the ones that
are concurrent: one ring step, one tree level, one exchange):
  1. every transfer is mapped to the resources it uses: the arcs (ring, slot, direction) along its shortest H/V ring path
     (xy route, D2D CS slot included, D2D port per direction) and the ejection port of the destination.
  2. two senders of the same label conflict if their transfers share a resource; transfers of the same sender never
     conflict (the core round-robins them).
  3. greedy graph colouring of the senders (ordered by core id); pace_k = number of colours of the label group,
     pace_phase = colour of the sender.  Flits of conflicting senders then occupy different cycle slots (mod k), so on an
     idle bufferless ring they meet no other flit in the same slot.  --pace off gives k=1, phase=0.
"""
import argparse
import sys
from collections import defaultdict

NC = 192
FLIT = 64
OPS = ('allreduce', 'allgather', 'reduce', 'gather', 'broadcast')
ALGOS = ('flat_ring', 'hier_tree', '2d_rs_ag', 'rd_2d', 'one_shot_row')
TREE_FAMILY = {'flat_ring': 'chain', 'hier_tree': 'binary', '2d_rs_ag': 'chain', 'rd_2d': 'binomial', 'one_shot_row': 'star'}
LEADER = (2, 3)  # default leader (local row, col) when no root is given


def gid(t, r, c):
    return 48 * t + 8 * r + c


def loc(g):
    return g // 48, (g % 48) // 8, g % 8


def snake():
    out = []
    for gr in range(12):
        cols = range(16) if gr % 2 == 0 else range(15, -1, -1)
        for gc in cols:
            out.append(gid(2 * (gr // 6) + gc // 8, gr % 6, gc % 8))
    return out


def runs(chunks):
    """Sorted iterable of ints -> list of half-open (lo, hi) runs."""
    out = []
    for c in sorted(chunks):
        if out and out[-1][1] == c:
            out[-1][1] = c + 1
        else:
            out.append([c, c + 1])
    return [tuple(r) for r in out]


class Sched:
    def __init__(self, op, algo, size, root, nchunks, cb):
        self.op, self.algo, self.size, self.root, self.nchunks, self.cb = op, algo, size, root, nchunks, cb
        self.rows = []  # [src, dst, lo, hi, bytes, op, deps, label]
        self.arr = defaultdict(list)
        self.pending = None
        self.label = 'x'
        self.phases = []
        self.slot = None

    def phase(self, name):
        if self.phases and self.phases[-1][2] is None:
            self.phases[-1][2] = len(self.rows)
        self.phases.append([name, len(self.rows), None])

    def begin(self):
        self.pending = []

    def end(self):
        for dst, rec in self.pending:
            self.arr[dst].append(rec)
        self.pending = None

    def add(self, src, dst, lo, hi, op):
        assert src != dst and lo < hi
        deps = sorted({i for (i, a, b) in self.arr[src] if a < hi and lo < b})
        tid = len(self.rows)
        self.rows.append([src, dst, lo, hi, (hi - lo) * self.cb, op, deps, self.label])
        rec = (tid, lo, hi)
        if self.pending is not None:
            self.pending.append((dst, rec))
        else:
            self.arr[dst].append(rec)
        return tid

    def send_set(self, src, dst, chunks, op):
        for lo, hi in runs(chunks):
            self.add(src, dst, lo, hi, op)

    def finish(self):
        if self.phases and self.phases[-1][2] is None:
            self.phases[-1][2] = len(self.rows)


# ---------------------------------------------------------------- building blocks
def ring_rs(s, groups, own, tag):
    """Ring reduce-scatter. groups: lists of cores in ring order; all members of a group own the same interval own[core]=(lo,hi),
    split in n equal shards. Step t: member i sends shard (i-t)%n to i+1 (reduce). Afterwards member i owns shard (i+1)%n."""
    n = len(groups[0])
    for t in range(n - 1):
        s.label = f'{tag}-rs{t}'
        s.begin()
        for g in groups:
            lo, hi = own[g[0]]
            w = (hi - lo) // n
            assert w * n == hi - lo, (lo, hi, n)
            for i in range(n):
                k = (i - t) % n
                s.add(g[i], g[(i + 1) % n], lo + k * w, lo + (k + 1) * w, 'reduce')
        s.end()
    for g in groups:
        lo, hi = own[g[0]]
        w = (hi - lo) // n
        for i in range(n):
            k = (i + 1) % n
            own[g[i]] = (lo + k * w, lo + (k + 1) * w)


def ring_ag(s, groups, held, tag):
    """Ring allgather over arbitrary held sets: step t member i sends the set member (i-t)%n started with to i+1."""
    n = len(groups[0])
    blk = {g[i]: set(held[g[i]]) for g in groups for i in range(n)}
    for t in range(n - 1):
        s.label = f'{tag}-ag{t}'
        s.begin()
        for g in groups:
            for i in range(n):
                s.send_set(g[i], g[(i + 1) % n], blk[g[(i - t) % n]], 'copy')
        s.end()
    for g in groups:
        u = set()
        for c in g:
            u |= blk[c]
        for c in g:
            held[c] = set(u)


def halve(s, pairs, held, tag):
    """Recursive halving step: pairs (a,b), a keeps the lower half of the (identical) held set, b the upper half."""
    s.label = tag
    s.begin()
    for a, b in pairs:
        h = sorted(held[a])
        lo, hi = set(h[:len(h) // 2]), set(h[len(h) // 2:])
        s.send_set(a, b, hi, 'reduce')
        s.send_set(b, a, lo, 'reduce')
        held[a], held[b] = lo, hi
    s.end()


def exchange(s, pairs, held, tag, op='copy'):
    """Both members send everything they hold to the partner (recursive doubling step)."""
    s.label = tag
    s.begin()
    for a, b in pairs:
        s.send_set(a, b, held[a], op)
        s.send_set(b, a, held[b], op)
    s.end()
    for a, b in pairs:
        held[a] = held[b] = held[a] | held[b]


def groups_row(): return [[gid(t, r, c) for c in range(8)] for t in range(4) for r in range(6)]
def groups_col(): return [[gid(t, r, c) for r in range(6)] for t in range(4) for c in range(8)]


# ---------------------------------------------------------------- trees
def shape(fam, n, p):
    """children lists (position -> ordered positions) of a tree over n members with root position p."""
    ch = {i: [] for i in range(n)}
    if fam == 'star':
        ch[p] = [(p + k) % n for k in range(1, n)]
    elif fam == 'chain':
        order = [(p + k) % n for k in range(n)]
        for a, b in zip(order, order[1:]):
            ch[a].append(b)
    elif fam == 'binomial':
        for rel in range(n):
            lim = (rel & -rel) if rel else 1 << 10
            ks = [k for k in range(10, -1, -1) if (1 << k) < lim and rel + (1 << k) < n]
            ch[(p + rel) % n] += [(p + rel + (1 << k)) % n for k in ks]
    elif fam == 'binary':
        def rec(lst, leader):
            if len(lst) == 1:
                return
            h = len(lst) // 2
            a, b = lst[:h], lst[h:]
            if leader in a:
                mine, other, sub = a, b, b[0]
            else:
                mine, other, sub = b, a, a[-1]
            ch[leader].append(sub)
            rec(mine, leader)
            rec(other, sub)
        rec(list(range(n)), p)
    else:
        raise ValueError(fam)
    return ch


class Tree:
    def __init__(self):
        self.children = defaultdict(list)
        self.parent = {}
        self.kind = {}
        self.roots = []

    def edge(self, a, b, kind):
        self.children[a].append(b)
        self.parent[b] = a
        self.kind[b] = kind

    def prep(self):
        self.order, self.depth, self.height, self.size = [], {}, {}, {}
        self.slot, self.post = {}, []
        for r in self.roots:  # BFS and DFS preorder per root
            self.depth[r] = 0
            q = [r]
            while q:
                n = q.pop(0)
                self.order.append(n)
                for c in self.children[n]:
                    self.depth[c] = self.depth[n] + 1
                    q.append(c)
        cnt = [0]

        def dfs(n):
            self.slot[n] = cnt[0]
            cnt[0] += 1
            sz, h = 1, 0
            for c in self.children[n]:
                dfs(c)
                sz += self.size[c]
                h = max(h, self.height[c] + 1)
            self.size[n], self.height[n] = sz, h
            self.post.append(n)
        for r in self.roots:
            dfs(r)
        assert len(self.order) == NC, len(self.order)
        return self


def reticle_tree(T, fam, t, lr, lc):
    for a, cl in shape(fam, 6, lr).items():
        for b in cl:
            T.edge(gid(t, a, lc), gid(t, b, lc), 'col')
    for r in range(6):
        for a, cl in shape(fam, 8, lc).items():
            for b in cl:
                T.edge(gid(t, r, a), gid(t, r, b), 'row')


def ret_edges(fam, t0):
    x, y, d = t0 ^ 1, t0 ^ 2, t0 ^ 3
    if fam == 'star':
        return [(t0, x), (t0, y), (t0, d)]
    if fam == 'chain':
        return [(t0, x), (x, d), (d, y)]
    return [(t0, x), (t0, y), (y, d)]  # binary/binomial: X pair then Y pair


def hier_tree(fam, root):
    t0, lr, lc = loc(root)
    T = Tree()
    for t in range(4):
        reticle_tree(T, fam, t, lr, lc)
    for a, b in ret_edges(fam, t0):
        T.edge(gid(a, lr, lc), gid(b, lr, lc), 'ret')
    T.roots = [root]
    return T.prep()


def chain_tree(root):
    order = snake()
    i0 = order.index(root)
    order = order[i0:] + order[:i0]
    T = Tree()
    for a, b in zip(order, order[1:]):
        T.edge(a, b, 'chain')
    T.roots = [root]
    return T.prep()


def label_up(T, n):
    return f'up-{T.kind[n]}-h{T.height[n]}'


def label_dn(T, n):
    return f'dn-{T.kind[n]}-d{T.depth[n]}'


KIND_UP = ('chain', 'row', 'col', 'ret')
KIND_DN = ('ret', 'col', 'row', 'chain')


def tree_reduce(s, T, nb):
    for kind in KIND_UP:
        es = [n for n in T.post if n in T.parent and T.kind[n] == kind]
        if not es:
            continue
        s.phase(f'reduce-{kind}')
        for j in range(nb):
            for n in es:
                s.label = label_up(T, n)
                s.add(n, T.parent[n], j, j + 1, 'reduce')


def tree_bcast(s, T, nb):
    for kind in KIND_DN:
        es = [n for n in T.order if n in T.parent and T.kind[n] == kind]
        if not es:
            continue
        s.phase(f'bcast-{kind}')
        for j in range(nb):
            for n in es:
                s.label = label_dn(T, n)
                s.add(T.parent[n], n, j, j + 1, 'copy')


def tree_gather(s, T):
    for kind in KIND_UP:
        es = [n for n in T.post if n in T.parent and T.kind[n] == kind]
        if not es:
            continue
        s.phase(f'gather-{kind}')
        for n in es:
            s.label = label_up(T, n)
            s.add(n, T.parent[n], T.slot[n], T.slot[n] + T.size[n], 'copy')


# ---------------------------------------------------------------- algorithms
def nchunks_for(size, chunk):
    return max(1, -(-size // chunk)) if chunk else 1


def gen_rooted(op, algo, size, root, chunk):
    fam = TREE_FAMILY[algo]
    T = chain_tree(root) if algo == 'flat_ring' else hier_tree(fam, root)
    if op == 'gather':
        s = Sched(op, algo, size, root, NC, size)
        s.slot = [T.slot[g] for g in range(NC)]
        if algo == 'flat_ring':
            # chain: every block is forwarded hop by hop on its own (store-and-forward of whole subtrees would serialise)
            s.phase('gather-chain')
            for g in T.order[1:]:
                path = [g]
                while path[-1] in T.parent:
                    path.append(T.parent[path[-1]])
                for a, b in zip(path, path[1:]):
                    s.label = f'gather-d{T.depth[a]}'
                    s.add(a, b, T.slot[g], T.slot[g] + 1, 'copy')
        else:
            tree_gather(s, T)
    else:
        nb = nchunks_for(size, chunk)
        s = Sched(op, algo, size, root, nb, -(-size // nb))
        (tree_reduce if op == 'reduce' else tree_bcast)(s, T, nb)
    return s


def gen_hier_tree_all(op, size, chunk):
    lr, lc = LEADER
    T = Tree()
    for t in range(4):
        reticle_tree(T, 'binary', t, lr, lc)
    T.roots = [gid(t, lr, lc) for t in range(4)]
    T.prep()
    lead = T.roots
    if op == 'allreduce':
        nb = nchunks_for(size, chunk)
        s = Sched(op, 'hier_tree', size, -1, nb, -(-size // nb))
        tree_reduce(s, T, nb)
        for name, x in (('X', 1), ('Y', 2)):
            s.phase(f'exchange-{name}')
            s.label = f'ex-{name}'
            s.begin()
            for j in range(nb):
                for t in range(4):
                    s.add(lead[t], lead[t ^ x], j, j + 1, 'reduce')
            s.end()
        tree_bcast(s, T, nb)
        return s
    s = Sched(op, 'hier_tree', size, -1, NC, size)
    s.slot = [T.slot[g] for g in range(NC)]
    tree_gather(s, T)
    held = {t: (T.slot[lead[t]], T.slot[lead[t]] + T.size[lead[t]]) for t in range(4)}
    for name, x in (('X', 1), ('Y', 2)):
        s.phase(f'exchange-{name}')
        s.label = f'ex-{name}'
        s.begin()
        for t in range(4):
            s.add(lead[t], lead[t ^ x], held[t][0], held[t][1], 'copy')
        s.end()
        held = {t: (min(held[t][0], held[t ^ x][0]), max(held[t][1], held[t ^ x][1])) for t in range(4)}
    assert all(h == (0, NC) for h in held.values())
    piece = max(1, chunk // size) if chunk else 8  # pipeline the downward broadcast in groups of 8 blocks
    for kind in KIND_DN:
        es = [n for n in T.order if n in T.parent and T.kind[n] == kind]
        if not es:
            continue
        s.phase(f'bcast-{kind}')
        for a in range(0, NC, piece):
            for n in es:
                s.label = label_dn(T, n)
                s.add(T.parent[n], n, a, min(NC, a + piece), 'copy')
    return s


def gen_flat_ring(op, size, chunk):
    order = snake()
    if op == 'allreduce':
        s = Sched(op, 'flat_ring', size, -1, NC, -(-size // NC))
        own = {g: (0, NC) for g in order}
        s.phase('reduce-scatter')
        ring_rs(s, [order], own, 'ring')
        held = {g: set(range(*own[g])) for g in order}
        s.phase('allgather')
        ring_ag(s, [order], held, 'ring')
    else:
        s = Sched(op, 'flat_ring', size, -1, NC, size)
        s.slot = [0] * NC
        for i, g in enumerate(order):
            s.slot[g] = i
        held = {g: {s.slot[g]} for g in order}
        s.phase('allgather')
        ring_ag(s, [order], held, 'ring')
    return s


def ret_pairs(x):
    """Corresponding cores of reticle pairs t, t^x (x=1: X pair over D2D H ports, x=2: Y pair over V ports)."""
    return [(gid(t, r, c), gid(t ^ x, r, c)) for t in range(4) if not t & x for r in range(6) for c in range(8)]


def gen_2d_rs_ag(op, size, chunk):
    rows, cols = groups_row(), groups_col()
    if op == 'allreduce':
        s = Sched(op, '2d_rs_ag', size, -1, NC, -(-size // NC))
        own = {g: (0, NC) for g in range(NC)}
        s.phase('rs-row'); ring_rs(s, rows, own, 'row')
        s.phase('rs-col'); ring_rs(s, cols, own, 'col')
        held = {g: set(range(*own[g])) for g in range(NC)}
        s.phase('rs-ret-X'); halve(s, ret_pairs(1), held, 'ret-rsX')
        s.phase('rs-ret-Y'); halve(s, ret_pairs(2), held, 'ret-rsY')
        s.phase('ag-ret-Y'); exchange(s, ret_pairs(2), held, 'ret-agY')
        s.phase('ag-ret-X'); exchange(s, ret_pairs(1), held, 'ret-agX')
        s.phase('ag-col'); ring_ag(s, cols, held, 'col')
        s.phase('ag-row'); ring_ag(s, rows, held, 'row')
    else:
        s = Sched(op, '2d_rs_ag', size, -1, NC, size)
        s.slot = list(range(NC))
        held = {g: {g} for g in range(NC)}
        s.phase('ag-row'); ring_ag(s, rows, held, 'row')
        s.phase('ag-col'); ring_ag(s, cols, held, 'col')
        s.phase('ag-ret-X'); exchange(s, ret_pairs(1), held, 'ret-agX')
        s.phase('ag-ret-Y'); exchange(s, ret_pairs(2), held, 'ret-agY')
    return s


def gen_rd_2d(op, size, chunk):
    nb = 384 if op == 'allreduce' else NC
    s = Sched(op, 'rd_2d', size, -1, nb, -(-size // nb) if op == 'allreduce' else size)
    red = op == 'allreduce'
    if red:
        held = {g: set(range(nb)) for g in range(NC)}
    else:
        s.slot = list(range(NC))
        held = {g: {g} for g in range(NC)}
    step = halve if red else exchange
    # dimension H: partner c ^ (1<<k)
    hp = lambda k: [(gid(t, r, c), gid(t, r, c ^ (1 << k))) for t in range(4) for r in range(6) for c in range(8) if not c & (1 << k)]
    # dimension V: fold rows 4->3, 5->0, then partners r ^ (1<<k) on rows 0..3
    vp = lambda k: [(gid(t, r, c), gid(t, r ^ (1 << k), c)) for t in range(4) for c in range(8) for r in range(4) if not r & (1 << k)]
    fold = [(gid(t, 4, c), gid(t, 3, c)) for t in range(4) for c in range(8)] + [(gid(t, 5, c), gid(t, 0, c)) for t in range(4) for c in range(8)]

    def do_fold():
        s.label = 'v-fold'
        s.begin()
        for e, p in fold:
            s.send_set(e, p, held[e], 'reduce' if red else 'copy')
        s.end()
        for e, p in fold:
            held[p] = held[p] | held[e]
            if red:
                held[e] = set()

    def do_unfold():
        s.label = 'v-unfold'
        s.begin()
        for e, p in fold:
            s.send_set(p, e, held[p] - held[e], 'copy')
        s.end()
        for e, p in fold:
            held[e] = set(held[p])

    ags = []  # allreduce: doubling steps replayed in reverse
    for k in range(3):
        s.phase(f'h-{k}'); step(s, hp(k), held, f'h-{k}')
        ags.append(('h', k))
    s.phase('v-fold'); do_fold()
    for k in range(2):
        s.phase(f'v-{k}'); step(s, vp(k), held, f'v-{k}')
        ags.append(('v', k))
    for x, nm in ((1, 'X'), (2, 'Y')):
        s.phase(f'ret-{nm}'); step(s, ret_pairs(x), held, f'ret-{nm}')
        ags.append(('r', x))
    if red:
        for kind, k in reversed(ags):
            pr = {'h': lambda: hp(k), 'v': lambda: vp(k), 'r': lambda: ret_pairs(k)}[kind]()
            if kind == 'v' and k == 0:
                s.phase(f'ag-{kind}{k}'); exchange(s, pr, held, f'ag-{kind}{k}')
                s.phase('v-unfold'); do_unfold()
                continue
            s.phase(f'ag-{kind}{k}'); exchange(s, pr, held, f'ag-{kind}{k}')
    else:
        # allgather: unfold must come after the last V doubling step and before the reticle steps; handled below
        pass
    return s


def gen_rd_2d_allgather(size, chunk):
    s = Sched('allgather', 'rd_2d', size, -1, NC, size)
    s.slot = list(range(NC))
    held = {g: {g} for g in range(NC)}
    hp = lambda k: [(gid(t, r, c), gid(t, r, c ^ (1 << k))) for t in range(4) for r in range(6) for c in range(8) if not c & (1 << k)]
    vp = lambda k: [(gid(t, r, c), gid(t, r ^ (1 << k), c)) for t in range(4) for c in range(8) for r in range(4) if not r & (1 << k)]
    fold = [(gid(t, 4, c), gid(t, 3, c)) for t in range(4) for c in range(8)] + [(gid(t, 5, c), gid(t, 0, c)) for t in range(4) for c in range(8)]
    for k in range(3):
        s.phase(f'h-{k}'); exchange(s, hp(k), held, f'h-{k}')
    s.phase('v-fold')
    s.label = 'v-fold'
    s.begin()
    for e, p in fold:
        s.send_set(e, p, held[e], 'copy')
    s.end()
    for e, p in fold:
        held[p] = held[p] | held[e]
    for k in range(2):
        s.phase(f'v-{k}'); exchange(s, vp(k), held, f'v-{k}')
    s.phase('v-unfold')
    s.label = 'v-unfold'
    s.begin()
    for e, p in fold:
        s.send_set(p, e, held[p] - held[e], 'copy')
    s.end()
    for e, p in fold:
        held[e] = set(held[p])
    s.phase('ret-X'); exchange(s, ret_pairs(1), held, 'ret-X')
    s.phase('ret-Y'); exchange(s, ret_pairs(2), held, 'ret-Y')
    return s


def gen_one_shot(op, size, chunk):
    red = op == 'allreduce'
    nb = nchunks_for(size, chunk) if red else NC
    s = Sched(op, 'one_shot_row', size, -1, nb, -(-size // nb) if red else size)
    if not red:
        s.slot = list(range(NC))
    held = {g: (set(range(nb)) if red else {g}) for g in range(NC)}
    dims = [('row', lambda g: [gid(loc(g)[0], loc(g)[1], c) for c in range(8) if c != loc(g)[2]]),
            ('col', lambda g: [gid(loc(g)[0], r, loc(g)[2]) for r in range(6) if r != loc(g)[1]]),
            ('ret', lambda g: [gid(t, loc(g)[1], loc(g)[2]) for t in range(4) if t != loc(g)[0]])]
    for nm, peers in dims:
        s.phase(nm)
        s.label = nm
        s.begin()
        for g in range(NC):
            for d in peers(g):
                if red:
                    for j in range(nb):
                        s.add(g, d, j, j + 1, 'reduce')
                else:
                    s.send_set(g, d, held[g], 'copy')
        s.end()
        if not red:
            nh = {g: set().union(held[g], *[held[d] for d in peers(g)]) for g in range(NC)}
            held = nh
    return s


def generate_sched(op, algo, size, root=0, chunk=0, pace=True, pace_kmax=0):
    assert op in OPS and algo in ALGOS
    if op in ('reduce', 'gather', 'broadcast'):
        s = gen_rooted(op, algo, size, root, chunk)
    elif algo == 'flat_ring':
        s = gen_flat_ring(op, size, chunk)
    elif algo == 'hier_tree':
        s = gen_hier_tree_all(op, size, chunk)
    elif algo == '2d_rs_ag':
        s = gen_2d_rs_ag(op, size, chunk)
    elif algo == 'rd_2d':
        s = gen_rd_2d(op, size, chunk) if op == 'allreduce' else gen_rd_2d_allgather(size, chunk)
    else:
        s = gen_one_shot(op, size, chunk)
    s.finish()
    s.root = root if op in ('reduce', 'gather', 'broadcast') else -1
    s.pace = assign_pace(s, pace_kmax) if pace else None
    return s


# ---------------------------------------------------------------- pacing
def _arcs(key, n, a, b):
    """Directed arcs of the shortest cyclic path a->b on a ring with n slots (ties go up)."""
    if a == b:
        return []
    up = (b - a) % n
    out = []
    if up <= n - up:
        for k in range(up):
            out.append((key, (a + k) % n, 1))
    else:
        for k in range(n - up):
            out.append((key, (a - k) % n, -1))
    return out


def _hpos(t, c):  # slot of core column c on an H ring; D2D CS is the last slot (east, C=0) or the first (west, C=1)
    return c + (t % 2)


def _hd2d(t):
    return 8 if t % 2 == 0 else 0


def _vpos(t, r):
    return r + (t // 2)


def _vd2d(t):
    return 6 if t // 2 == 0 else 0


def path_resources(src, dst):
    """Ring arcs, D2D ports and ejection port of an xy-routed transfer (H leg first, then V leg)."""
    ts, rs, cs = loc(src)
    td, rd, cd = loc(dst)
    res = {('E', dst)}
    t, r, c = ts, rs, cs  # current ring position (reticle, row, col)
    if ts % 2 != td % 2:  # X crossing on row rs
        res.update(_arcs(('H', t, r), 9, _hpos(t, c), _hd2d(t)))
        res.add(('Dh', t, r))
        t ^= 1
        res.update(_arcs(('H', t, r), 9, _hd2d(t), _hpos(t, cd)))
    else:
        res.update(_arcs(('H', t, r), 9, _hpos(t, c), _hpos(t, cd)))
    c = cd
    if ts // 2 != td // 2:  # Y crossing on column cd
        res.update(_arcs(('V', t, c), 7, _vpos(t, r), _vd2d(t)))
        res.add(('Dv', t, c))
        t ^= 2
        res.update(_arcs(('V', t, c), 7, _vd2d(t), _vpos(t, rd)))
    else:
        res.update(_arcs(('V', t, c), 7, _vpos(t, r), _vpos(t, rd)))
    return res


def assign_pace(s, kmax=0):
    groups = defaultdict(lambda: defaultdict(set))  # label -> src -> resources
    cache = {}
    for src, dst, lo, hi, nbytes, op, deps, label in s.rows:
        if (src, dst) not in cache:
            cache[(src, dst)] = path_resources(src, dst)
        groups[label][src] |= cache[(src, dst)]
    out = {}
    for label, srcs in groups.items():
        owner = defaultdict(list)
        for src in sorted(srcs):
            for r in srcs[src]:
                owner[r].append(src)
        color = {}
        for src in sorted(srcs):
            used = set()
            for r in srcs[src]:
                for o in owner[r]:
                    if o != src and o in color:
                        used.add(color[o])
            c = 0
            while c in used:
                c += 1
            color[src] = c
        k = max(color.values()) + 1
        if kmax and k > kmax:  # cap the period: colours fold modulo kmax (conflicting senders may then share a slot)
            k = kmax
            color = {src: c % kmax for src, c in color.items()}
        out[label] = (k, color)
    return out


# ---------------------------------------------------------------- output / check
def to_csv(s):
    L = [f'#meta op={s.op} algo={s.algo} size={s.size} root={s.root} nchunks={s.nchunks} chunk_bytes={s.cb} '
         f'pace={"on" if s.pace else "off"} transfers={len(s.rows)}']
    if s.slot is not None:
        L.append('#slot ' + ','.join(map(str, s.slot)))
    for name, lo, hi in s.phases:
        L.append(f'#phase {name} {lo} {hi}')
    L.append('id,src,dst,chunk_lo,chunk_hi,bytes,op,deps,pace_k,pace_phase')
    for i, (src, dst, lo, hi, nbytes, op, deps, label) in enumerate(s.rows):
        k, ph = 1, 0
        if s.pace:
            k, color = s.pace[label]
            ph = color[src]
        L.append(f'{i},{src},{dst},{lo},{hi},{nbytes},{op},{";".join(map(str, deps))},{k},{ph}')
    return '\n'.join(L) + '\n'


def check(s):
    """Timing independent functional replay (V4 on the schedule itself). The payload of a transfer is the source's initial
    contribution plus the payloads of the transfers it depends on (the only arrivals guaranteed visible at its start; extra
    arrivals can only add bits). Final state = initial | payloads of all transfers into the core."""
    nch, op = s.nchunks, s.op
    ini = [[0] * nch for _ in range(NC)]
    if op in ('allreduce', 'reduce'):
        for g in range(NC):
            ini[g] = [1 << g] * nch
    elif op == 'broadcast':
        ini[s.root] = [1 << s.root] * nch
    else:
        for g in range(NC):
            ini[g][s.slot[g]] = 1 << g
    pay = []
    for i, (src, dst, lo, hi, nbytes, o, deps, label) in enumerate(s.rows):
        assert all(d < i for d in deps)
        p = ini[src][lo:hi]
        for d in deps:
            dl, dh = s.rows[d][2], s.rows[d][3]
            for c in range(max(lo, dl), min(hi, dh)):
                p[c - lo] |= pay[d][c - dl]
        pay.append(p)
    st = [list(x) for x in ini]
    for i, r in enumerate(s.rows):
        for k, v in enumerate(pay[i]):
            st[r[1]][r[2] + k] |= v
    full = (1 << NC) - 1
    if op == 'allreduce':
        want = {g: [full] * nch for g in range(NC)}
    elif op == 'reduce':
        want = {s.root: [full] * nch}
    elif op == 'broadcast':
        want = {g: [1 << s.root] * nch for g in range(NC)}
    else:
        owner = {sl: g for g, sl in enumerate(s.slot)}
        exp = [1 << owner[c] for c in range(nch)]
        want = {g: exp for g in (range(NC) if op == 'allgather' else [s.root])}
    for g, w in want.items():
        if st[g] != w:
            return [f'core {g} state mismatch']
    return []


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--op', choices=OPS, required=True)
    p.add_argument('--algo', choices=ALGOS, required=True)
    p.add_argument('--size', type=int, required=True, help='message bytes per core S')
    p.add_argument('--root', type=int, default=0)
    p.add_argument('--chunk', type=int, default=0, help='pipelining chunk bytes (0 = no pipelining)')
    p.add_argument('--pace', choices=('on', 'off'), default='on')
    p.add_argument('--pace-kmax', type=int, default=0, help='cap pace_k (0 = no cap)')
    p.add_argument('--out', required=True)
    a = p.parse_args()
    s = generate_sched(a.op, a.algo, a.size, a.root, a.chunk, a.pace == 'on', a.pace_kmax)
    bad = check(s)
    if bad:
        print('SCHEDULE CHECK FAILED:', bad, file=sys.stderr)
        return 1
    open(a.out, 'w').write(to_csv(s))
    print(f'{a.op} {a.algo} S={a.size}: {len(s.rows)} transfers, {s.nchunks} chunks of {s.cb} B -> {a.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
