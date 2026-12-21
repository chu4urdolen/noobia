"""Run a private, time-limited Unbound DoT proof from noob.json."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from noob import Noob


def integer(settings, key, default, minimum, maximum):
    value = settings.get(key, default)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{key} must be an integer from {minimum} to {maximum}")
    return value


def environment(settings, action):
    state = settings.get("state", "/run/noobia-dns-trial")
    if not isinstance(state, str) or not re.fullmatch(r"/[\w./-]+", state) or ".." in Path(state).parts:
        raise ValueError("state must be an absolute path for the private trial directory")
    env = {"DNS_TRIAL_STATE": state}
    if action != "enable":
        return env
    listen = integer(settings, "listen_port", 1053, 1024, 65535)
    upstream_port = integer(settings, "upstream_port", 853, 1, 65535)
    if upstream_port == 53:
        raise ValueError("the TLS upstream port must differ from plaintext DNS port 53")
    delay = integer(settings, "duration", 120, 30, 600)
    upstreams = settings.get("upstreams")
    if not isinstance(upstreams, list) or not upstreams:
        raise ValueError("configure dns_trial.upstreams with IP and TLS name")
    lines = []
    for upstream in upstreams:
        if not isinstance(upstream, dict):
            raise ValueError("each upstream needs an IP and TLS name")
        address = ipaddress.ip_address(upstream.get("address"))
        name = upstream.get("tls_name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", name):
            raise ValueError("invalid upstream TLS name")
        lines.append(f"    forward-addr: {address}@{upstream_port}#{name}")
    config = f'''server:
    interface: 127.0.0.1
    port: {listen}
    access-control: 127.0.0.0/8 allow
    chroot: ""
    username: ""
    directory: ""
    pidfile: ""
    use-syslog: no
    tls-cert-bundle: "/etc/ssl/certs/ca-certificates.crt"

forward-zone:
    name: "."
    forward-tls-upstream: yes
    forward-first: no
''' + "\n".join(lines)
    return dict(env, DNS_TRIAL_CONFIG=config, DNS_TRIAL_DELAY=str(delay),
                DNS_TRIAL_LISTEN_PORT=str(listen), DNS_TRIAL_DOT_PORT=str(upstream_port))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("enable", "disable", "status"))
    parser.add_argument("--config", help="path to noob.json")
    args = parser.parse_args()
    if args.action == "enable" and os.geteuid() == 0:
        parser.exit(2, "dns trial: enable as an unprivileged user\n")
    try:
        settings = Noob.load(args.config).config.get("dns_trial", {})
        if not isinstance(settings, dict):
            raise ValueError("dns_trial must be an object")
        env = environment(settings, args.action)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"dns trial: {exc}\n")
    return subprocess.call(["/bin/sh", str(Path(__file__).with_name("trial.sh")), args.action],
                           env={**os.environ, **env})


if __name__ == "__main__":
    sys.exit(main())
