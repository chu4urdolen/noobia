# Iris VM recovery baseline

On 2026-11-29, Aria read `/programs/runtime_last.nvm` through Neo's private
USB `SD_READ` command without stopping or replacing the active VM. The runtime
reported `stored=1 bytes=138 autorun=1 state=restored:autorun`. The complete
138-byte read passed `esp/common/tools/noob_vm_asm.py` validation and matched
`iris/programs/vm_police_on_all.hex` byte for byte. Its SHA-256 is
`f25ced2738fd1668ad29d17632a5a75aaf60f65320743f36da23be8847bcf06e`.
The exact read is preserved privately at
`/noobia/iris/private/vm/2026-11-29-active.nvm`.

The snapshot is a recovery baseline, not authorization to replace the running
program. Before any VM deployment, read and validate a fresh snapshot; stage
the candidate; record the current `VM_LAST_STATUS`, `STATUS`, native threads,
and sequence state; then have Dushich review the install packet. After a
deployment, compare the stored snapshot byte for byte with the candidate and
check status and detector behavior. If verification fails, restore the fresh
backup and verify its SHA-256 and autorun state. Never clear the last-program
snapshot as a rollback shortcut.
