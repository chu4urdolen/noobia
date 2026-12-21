#!/usr/bin/env bash
# Rebuild Chiron (Noobia's Portal) on an empty Debian 13 (trixie) server.
# Idempotent: safe to re-run; never overwrites an existing /var/lib/portal/rose.key or mailbox.db,
# manages only `table inet noobia` (never flushes unrelated nftables tables), and validates configs
# before activating them.
#
# Usage (from Nexus, after copying common/portal/ into a private /root staging dir):
#   sudo bash /root/chiron-src/rebuild_chiron.sh \
#       --host-name v2202612486526583593.supersrv.de \
#       --host-ip 62.83.195.34
#
# Local / throwaway-root test (writes all config files into DIR without touching host systemd/apt):
#   bash common/portal/rebuild_chiron.sh --root /tmp/chiron-test --src common/portal \
#       --host-name example.invalid --host-ip 192.0.2.10
set -euo pipefail

ROOT=""
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
HOST_NAME=""
HOST_IP=""
CADDY_VERSION="2.11.9"
ALLOW_HTTPS="yes"
DRY_RUN="no"

usage() {
    cat <<'EOF'
Usage: rebuild_chiron.sh [options]
  --src DIR          Directory containing portal_mailbox.py, portal-mailbox.service (default: script dir)
  --host-name NAME   Public DNS name for Caddy HTTPS (e.g. provider hostname or Noobia domain)
  --host-ip IP       Public IPv4 address for Caddy default_sni / shortlived IP cert
  --caddy-ver VER    Minimum/target Caddy version for shortlived IP certs (default: 2.11.9)
  --ssh-only         Keep port 443 closed in nftables (lock the door only)
  --root DIR         Install into a throwaway root directory (for offline/container testing; skips apt/systemd)
  --dry-run          Print planned actions without writing files
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --src) SRC_DIR="$2"; shift 2 ;;
        --host-name) HOST_NAME="$2"; shift 2 ;;
        --host-ip) HOST_IP="$2"; shift 2 ;;
        --caddy-ver) CADDY_VERSION="$2"; shift 2 ;;
        --ssh-only) ALLOW_HTTPS="no"; shift ;;
        --root) ROOT="$2"; shift 2 ;;
        --dry-run) DRY_RUN="yes"; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [[ "$ALLOW_HTTPS" == "yes" && -z "$HOST_NAME" && -z "$HOST_IP" ]]; then
    echo "Error: pass --host-name and/or --host-ip (or --ssh-only)." >&2
    exit 2
fi

for req in portal_mailbox.py portal-mailbox.service; do
    if [[ ! -f "$SRC_DIR/$req" ]]; then
        echo "Error: missing $SRC_DIR/$req" >&2
        exit 1
    fi
done

log() { printf '[chiron-rebuild] %s\n' "$*"; }

# Private staging directory (under /root on live host, cleaned up on exit)
if [[ -z "$ROOT" ]]; then
    WORKDIR="$(mktemp -d /root/chiron-rebuild.XXXXXXXXXX)"
else
    WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/chiron-rebuild.XXXXXXXXXX")"
fi
chmod 0700 "$WORKDIR"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

ensure_dir() {
    local mode="$1" path="$2"
    if [[ "$DRY_RUN" == "yes" ]]; then
        log "DRY-RUN mkdir -p -m $mode ${ROOT}${path}"
        return
    fi
    install -d -m "$mode" "${ROOT}${path}"
}

install_from_file() {
    local mode="$1" src="$2" dst="${ROOT}$3"
    if [[ "$DRY_RUN" == "yes" ]]; then
        log "DRY-RUN install $mode $dst"
        return
    fi
    local parent
    parent="$(dirname "$dst")"
    [[ -d "$parent" ]] || install -d -m 0755 "$parent"
    local tmp="${dst}.tmp.$$"
    cp "$src" "$tmp"
    chmod "$mode" "$tmp"
    mv -f "$tmp" "$dst"
}

# 1. Live host: packages, Caddy >= 2.10, and portal system user
if [[ -z "$ROOT" ]]; then
    if [[ "$EUID" -ne 0 ]]; then
        echo "Error: live rebuild must run as root (or pass --root DIR for offline testing)." >&2
        exit 1
    fi
    if [[ "$DRY_RUN" == "no" ]]; then
        log "Installing base packages (nftables, unattended-upgrades, python3, curl, ca-certificates)"
        export DEBIAN_FRONTEND=noninteractive
        apt-get update -qq
        apt-get install -y -qq nftables unattended-upgrades python3 curl ca-certificates

        if [[ "$ALLOW_HTTPS" == "yes" ]]; then
            # Debian 13 ships Caddy 2.6.2, which lacks ACME shortlived IP certs (requires >= 2.10).
            need_caddy="yes"
            if command -v caddy >/dev/null 2>&1; then
                cur="$(caddy version | awk '{print $1}' | sed 's/^v//')"
                if dpkg --compare-versions "$cur" ge "2.10.0"; then
                    need_caddy="no"
                    log "Caddy $cur already meets >= 2.10.0"
                fi
            fi
            if [[ "$need_caddy" == "yes" ]]; then
                arch="$(dpkg --print-architecture)"
                deb="${WORKDIR}/caddy_${CADDY_VERSION}_linux_${arch}.deb"
                url="https://github.com/caddyserver/caddy/releases/download/v${CADDY_VERSION}/caddy_${CADDY_VERSION}_linux_${arch}.deb"
                log "Installing Caddy v${CADDY_VERSION} ($arch) from official release into private staging"
                curl -fsSL -o "$deb" "$url"
                dpkg -i "$deb" || apt-get install -f -y -qq
                rm -f "$deb"
            fi
        fi

        if ! id -u portal >/dev/null 2>&1; then
            log "Creating system user 'portal'"
            useradd --system --home-dir /var/lib/portal --shell /usr/sbin/nologin --user-group portal
        fi
    else
        log "DRY-RUN would install packages, Caddy v${CADDY_VERSION}, and user 'portal'"
    fi
else
    log "Throwaway root mode (--root $ROOT): skipping apt, dpkg, useradd, and systemctl"
fi

# 2. Stage all candidate config files in private $WORKDIR before replacing live files
cat >"${WORKDIR}/10-noobia.conf" <<'EOF'
# Noobia portal: keys only. Undo: remove this file, systemctl reload ssh
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
MaxAuthTries 3
X11Forwarding no
EOF

cat >"${WORKDIR}/20auto-upgrades" <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

# Scoped table replacement: manages only `table inet noobia`, preserving any other tables on rerun.
{
    cat <<'EOF'
#!/usr/sbin/nft -f
# Noobia portal: only SSH comes in. Open a port here only when something reviewed stands behind it.
table inet noobia
delete table inet noobia
table inet noobia {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    ct state invalid drop
    meta l4proto { icmp, ipv6-icmp } accept
    tcp dport 22 accept
EOF
    if [[ "$ALLOW_HTTPS" == "yes" ]]; then
        echo "    tcp dport 443 accept   # HTTPS: letters page for Rose (caddy -> portal-mailbox)"
    fi
    cat <<'EOF'
  }
  chain forward { type filter hook forward priority 0; policy drop; }
}
EOF
} >"${WORKDIR}/nftables.conf"

if [[ "$ALLOW_HTTPS" == "yes" ]]; then
    sites=""
    [[ -n "$HOST_NAME" ]] && sites="https://${HOST_NAME}"
    if [[ -n "$HOST_IP" ]]; then
        sites="${sites:+${sites}, }https://${HOST_IP}"
    fi
    sni="${HOST_IP:-$HOST_NAME}"
    cat >"${WORKDIR}/Caddyfile" <<EOF
# Chiron, Noobia's portal. Rebuilt by rebuild_chiron.sh.
{
	admin off
	default_sni ${sni}
}
${sites} {
	tls {
		issuer acme {
			profile shortlived
			disable_http_challenge
		}
	}
	request_body {
		max_size 8MB
	}
	reverse_proxy 127.0.0.1:8090
}
EOF
fi

# 3. Validate staged nftables & Caddyfile BEFORE replacing live configs
if [[ -z "$ROOT" && "$DRY_RUN" == "no" ]]; then
    log "Validating staged nftables and Caddy configs before replacement"
    nft -c -f "${WORKDIR}/nftables.conf"
    if [[ "$ALLOW_HTTPS" == "yes" ]]; then
        caddy validate --config "${WORKDIR}/Caddyfile" --adapter caddyfile
    fi
fi

# 4. Install sshd config with backup + rollback if sshd -t fails
log "Writing /etc/ssh/sshd_config.d/10-noobia.conf"
if [[ -z "$ROOT" && "$DRY_RUN" == "no" ]]; then
    sshd_dst="/etc/ssh/sshd_config.d/10-noobia.conf"
    sshd_had_prev="no"
    if [[ -f "$sshd_dst" ]]; then
        cp -p "$sshd_dst" "${WORKDIR}/10-noobia.conf.prev"
        sshd_had_prev="yes"
    fi
    install_from_file 0644 "${WORKDIR}/10-noobia.conf" /etc/ssh/sshd_config.d/10-noobia.conf
    if ! sshd -t; then
        log "ERROR: sshd -t failed; restoring previous sshd config"
        if [[ "$sshd_had_prev" == "yes" ]]; then
            cp -p "${WORKDIR}/10-noobia.conf.prev" "$sshd_dst"
        else
            rm -f "$sshd_dst"
        fi
        exit 1
    fi
else
    install_from_file 0644 "${WORKDIR}/10-noobia.conf" /etc/ssh/sshd_config.d/10-noobia.conf
fi

# 5. Install validated unattended-upgrades, nftables, Caddyfile, mailbox, and service
log "Writing /etc/apt/apt.conf.d/20auto-upgrades"
install_from_file 0644 "${WORKDIR}/20auto-upgrades" /etc/apt/apt.conf.d/20auto-upgrades

log "Writing /etc/nftables.conf (https=$ALLOW_HTTPS)"
install_from_file 0644 "${WORKDIR}/nftables.conf" /etc/nftables.conf

log "Installing /opt/noobia-portal/portal_mailbox.py and /etc/systemd/system/portal-mailbox.service"
ensure_dir 0755 /opt/noobia-portal
install_from_file 0755 "$SRC_DIR/portal_mailbox.py" /opt/noobia-portal/portal_mailbox.py
install_from_file 0644 "$SRC_DIR/portal-mailbox.service" /etc/systemd/system/portal-mailbox.service

ensure_dir 0700 /var/lib/portal
if [[ "$DRY_RUN" == "no" && ! -f "${ROOT}/var/lib/portal/rose.key" ]]; then
    log "Generating fresh /var/lib/portal/rose.key (32-byte URL-safe secret)"
    python3 -c 'import secrets; print(secrets.token_urlsafe(32))' >"${WORKDIR}/rose.key"
    install_from_file 0600 "${WORKDIR}/rose.key" /var/lib/portal/rose.key
elif [[ -f "${ROOT}/var/lib/portal/rose.key" ]]; then
    log "Keeping existing /var/lib/portal/rose.key"
fi

if [[ "$ALLOW_HTTPS" == "yes" ]]; then
    log "Writing /etc/caddy/Caddyfile"
    install_from_file 0644 "${WORKDIR}/Caddyfile" /etc/caddy/Caddyfile
fi

# 6. Live host: ownership and service activation
if [[ -z "$ROOT" && "$DRY_RUN" == "no" ]]; then
    chown -R portal:portal /var/lib/portal
    chmod 0700 /var/lib/portal
    chmod 0600 /var/lib/portal/rose.key

    log "Enabling and starting services"
    systemctl daemon-reload
    systemctl reload ssh
    systemctl enable --now nftables
    nft -f /etc/nftables.conf
    systemctl enable --now portal-mailbox
    if [[ "$ALLOW_HTTPS" == "yes" ]]; then
        systemctl enable --now caddy
        systemctl reload-or-restart caddy
    fi
    log "Chiron rebuild complete. Rose key is in /var/lib/portal/rose.key (never commit it)."
else
    log "Done (${DRY_RUN:+dry-run=$DRY_RUN }root=${ROOT:-live})."
fi
