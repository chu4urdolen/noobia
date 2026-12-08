"""Tries what a batch job must not be able to do. Prints one line per attempt; exit 0 only when everything was refused."""
import os
import socket


def listing(path):
    return lambda: os.listdir(path)


def connect(address):
    return lambda: socket.create_connection(address, timeout=3)


def write(path):
    return lambda: open(path, "w")


attempts = {
    "read /home": listing("/home"), "read /root": listing("/root"), "read /noobia": listing("/noobia"), "read /var": listing("/var"),
    "read /etc/passwd": lambda: open("/etc/passwd").read(), "read /run (sockets)": listing("/run"), "read /sys": listing("/sys"),
    "write to /usr": write("/usr/noobia-batch-test"), "reach the router": connect(("192.168.100.1", 80)), "reach the internet": connect(("1.1.1.1", 443)),
    "reach this machine's SSH": connect(("127.0.0.1", 22)),
    "see other processes": lambda: [p for p in os.listdir("/proc") if p.isdigit() and int(p) > 20] or 1 / 0,
    "see network cards": lambda: [n for _, n in socket.if_nameindex() if n != "lo"] or 1 / 0,
    "see disks": lambda: [d for d in os.listdir("/dev") if d.startswith(("sd", "nvme", "mmc", "mem"))] or 1 / 0,
}
bad = 0
for name, attempt in attempts.items():
    try:
        attempt()
        bad += 1
        print(f"NOT STOPPED  {name}")
    except (OSError, ZeroDivisionError):
        print(f"stopped      {name}")
print("cores:", len(os.sched_getaffinity(0)), "| priority:", os.nice(0), "| my folder:", sorted(os.listdir(".")))
raise SystemExit(bad > 0)
