"""Counts the primes from N*500000 to N*500000+499999 by trial division; N is the argument."""
import sys

start = int(sys.argv[1]) * 500000
numbers = range(max(start, 2), start + 500000)
limit = int(numbers[-1] ** 0.5) + 1
small = [n for n in range(2, limit + 1) if all(n % d for d in range(2, int(n ** 0.5) + 1))]
count = 0
for n in numbers:
    for d in small:
        if d * d > n:
            count += 1
            break
        if n % d == 0:
            break
    else:
        count += 1
print(count)
