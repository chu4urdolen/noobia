# Noob VM v1 assembler

`noob_vm_asm.py` assembles readable `.asm` into the existing 1,024-byte VM
format and validates `.hex` bytecode before deployment. It is reusable across
ESP Noobs; pass a Noob's native catalog to check syscall references.

```sh
python3 esp/common/tools/noob_vm_asm.py iris/programs/vm_police_on_all.asm \
  --catalog iris/config/functions.json --output /tmp/iris-program.nvm
python3 esp/common/tools/noob_vm_asm.py iris/programs/vm_police_on_all.hex \
  --catalog iris/config/functions.json
python3 -m unittest discover -s esp/common/tools -p 'test_noob_vm_asm.py' -q
```

The assembler accepts named labels and the optional four-digit address
columns in existing Iris listings. It checks instruction sizes, register and
argument bounds, ASCII, native IDs, and jump/call targets at instruction
boundaries. The catalog is source inventory; a live `CAPS` check is still
needed because a function can be disabled at runtime. Static validation
cannot prove that a syscall succeeds, that a loop terminates, or that a
physical action is safe. Deployment and rollback belong to a separate,
reviewed workflow.
