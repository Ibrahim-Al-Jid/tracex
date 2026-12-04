"""Holdout power analysis for the R1.4 gates. Pure stdlib. Run: python3 power.py"""
import math
from math import comb, ceil

def wilson_lb(k, n, z=1.96):
    if n == 0: return None
    p = k / n; d = 1 + z*z/n
    return (p + z*z/(2*n) - z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / d

def binom_tail_ge(n, k, p):
    return sum(comb(n, i) * p**i * (1-p)**(n-i) for i in range(k, n+1))

print("1. Precision gate: smallest TP count that reaches Wilson95 LB >= 0.7, by false positives")
for fp in (0, 1, 2, 3, 5):
    tp = next(t for t in range(1, 200) if wilson_lb(t, t+fp) >= 0.7)
    print(f"   FP={fp}: need TP >= {tp}  (findings {tp+fp})")

print("\n2. Wilson LB for 'all findings correct' by number of findings")
for n in (3, 5, 6, 7, 9, 10, 15, 20, 30):
    print(f"   n={n}: LB={wilson_lb(n, n):.3f}")

print("\n3. Current holdout (10 labels). Baseline TP=6, FP=0, so baseline LB =", round(wilson_lb(6, 6), 3))
print("   Hybrid must have TP >= 7 (recall gain >= 0.10) and TP >= 9 (precision LB >= 0.7, FP=0): effectively TP >= 9 of 10")
for p in (0.7, 0.8, 0.9, 0.95):
    print(f"   if true hybrid recall = {p}: P(TP>=9 of 10) = {binom_tail_ge(10, 9, p):.2f}")

print("\n4. Labels needed so both gates can pass with a hybrid at true recall r")
print("   N labels, baseline recall b=0.6: TP needed = max(precision need (FP=0 -> 9), ceil((b+0.1)*N)); pass chance at true recall 0.85")
for N in (10, 15, 20, 30, 40, 60):
    need = max(9, ceil(round((0.6+0.1)*N, 9)))
    print(f"   N={N}: need TP>={need}; P(pass | r=0.85) = {binom_tail_ge(N, need, 0.85):.2f}")

print("\n5. Paired sign test on baseline misses (one-sided exact), hybrid never loses a baseline hit")
for misses in (4, 6, 8, 10):
    for wins in range(1, misses+1):
        p = 0.5**wins
        if p <= 0.10:
            print(f"   {misses} baseline misses on holdout: need to win >= {wins} of them (p={p:.3f})"); break
