; Counts the primes from {i}*1000 to {i}*1000+999; the answer is in r0. Start at {i} = 1.
    MOVI r0, 0
    MOVI r1, {i}
    MOVI r2, 1000
    MUL r1, r1, r2      ; r1 = the number being tested
    MOVI r7, 1          ; r2 = numbers left, r7 = one
next:
    MOVI r3, 2          ; r3 = divisor
divide:
    DIV r4, r1, r3      ; r4 = quotient
    MUL r5, r4, r3
    SUB r5, r1, r5      ; r5 = remainder
    JZ r5, done         ; divisible: not a prime
    DIV r6, r4, r3
    JZ r6, prime        ; quotient smaller than divisor: no divisor left to try
    ADD r3, r3, r7
    JMP divide
prime:
    ADD r0, r0, r7
done:
    ADD r1, r1, r7
    SUB r2, r2, r7
    JNZ r2, next
    HALT
