#!/usr/bin/env python3
"""GPU vectorized range-vs-range equity engine (flop/turn/river).

5-card strength lookup table is built with numba; 7-card hands are evaluated by
taking the max over 21 five-card subsets in Torch batches on CUDA.
"""
import math, os, time
import numpy as np
from numba import njit

TABLE_PATH = os.path.join(os.path.dirname(__file__), "data", "hand5_table.npy")

@njit
def _eval5(c0,c1,c2,c3,c4):
    cards = (c0,c1,c2,c3,c4)
    rc = np.zeros(13, np.int64)
    sc = np.zeros(4, np.int64)
    for c in cards:
        rc[c % 13] += 1
        sc[c // 13] += 1
    flush_suit = -1
    for s in range(4):
        if sc[s] >= 5: flush_suit = s
    present = np.zeros(15, np.int64)
    for r in range(13):
        if rc[r] > 0: present[r+2] = 1
    if rc[12] > 0: present[1] = 1  # A low straight
    straight = 0
    for hi in range(14, 4, -1):
        ok = True
        for k in range(5):
            if present[hi-k] == 0: ok = False; break
        if ok: straight = hi; break
    quads = np.zeros(13, np.int64)
    trips = np.zeros(13, np.int64)
    pairs = np.zeros(13, np.int64)
    singles = np.zeros(13, np.int64)
    for r in range(13):
        v = r + 2
        if rc[r] == 4: quads[r] = v
        elif rc[r] == 3: trips[r] = v
        elif rc[r] == 2: pairs[r] = v
        elif rc[r] == 1: singles[r] = v
    vals = np.zeros(5, np.int64)
    cat = 0
    if flush_suit >= 0 and straight > 0:
        cat = 8; vals[0] = straight
    else:
        q = -1; t = -1; p1 = -1; p2 = -1
        for r in range(12, -1, -1):
            if quads[r] and q < 0: q = r
            if trips[r] and t < 0: t = r
            if pairs[r]:
                if p1 < 0: p1 = r
                elif p2 < 0: p2 = r
        if q >= 0:
            cat = 7; vals[0] = q + 2
            for r in range(12, -1, -1):
                if r != q and rc[r] > 0: vals[1] = r + 2; break
        elif t >= 0 and p1 >= 0:
            cat = 6; vals[0] = t + 2; vals[1] = p1 + 2
        elif flush_suit >= 0:
            cat = 5; k = 0
            for r in range(12, -1, -1):
                # rank present in flush suit
                for c in cards:
                    if c // 13 == flush_suit and c % 13 == r:
                        vals[k] = r + 2; k += 1; break
                if k >= 5: break
        elif straight > 0:
            cat = 4; vals[0] = straight
        elif t >= 0:
            cat = 3; vals[0] = t + 2; k = 1
            for r in range(12, -1, -1):
                if r != t and rc[r] > 0:
                    vals[k] = r + 2; k += 1
                    if k >= 3: break
        elif p2 >= 0:
            cat = 2; vals[0] = p1 + 2; vals[1] = p2 + 2
            for r in range(12, -1, -1):
                if r != p1 and r != p2 and rc[r] > 0: vals[2] = r + 2; break
        elif p1 >= 0:
            cat = 1; vals[0] = p1 + 2; k = 1
            for r in range(12, -1, -1):
                if r != p1 and rc[r] > 0:
                    vals[k] = r + 2; k += 1
                    if k >= 4: break
        else:
            cat = 0; k = 0
            for r in range(12, -1, -1):
                if rc[r] > 0:
                    vals[k] = r + 2; k += 1
                    if k >= 5: break
    score = cat
    for i in range(5):
        score = score * 15 + vals[i]
    return score

@njit
def _build_table():
    # combinatorial rank of sorted 5-card indices: C(a,1)+C(b,2)+...
    C=np.zeros((53,6),np.int64)
    for n in range(53):
        C[n,0]=1
        for k in range(1,6):
            C[n,k]=0 if k>n else (1 if k==n or k==0 else C[n-1,k-1]+C[n-1,k])
    N=C[52,5]
    tab=np.zeros(N,np.int64)
    for a in range(48):
        for b in range(a+1,49):
            for c in range(b+1,50):
                for d in range(c+1,51):
                    for e in range(d+1,52):
                        idx=C[a,1]+C[b,2]+C[c,3]+C[d,4]+C[e,5]
                        tab[idx]=_eval5(a,b,c,d,e)
    return tab

def build_table(cache=True):
    if cache and os.path.exists(TABLE_PATH):
        return np.load(TABLE_PATH)
    os.makedirs(os.path.dirname(TABLE_PATH), exist_ok=True)
    t=time.time(); tab=_build_table(); print("table built",round(time.time()-t,2),"s",tab.shape,flush=True)
    if cache: np.save(TABLE_PATH,tab)
    return tab

def comb_table():
    C=np.zeros((53,6),np.int64)
    for n in range(53):
        C[n,0]=1
        for k in range(1,6):
            C[n,k]=0 if k>n else (1 if k==n else C[n-1,k-1]+C[n-1,k])
    return C

def test_eval5():
    tab=build_table()
    C=comb_table()
    for cards in [(51,47,43,39,35),(0,1,2,3,4),(0,13,26,39,1)]:
        s=sorted(cards); idx=sum(int(C[s[k],k+1]) for k in range(5))
        print(cards,tab[idx],_eval5(*cards))
