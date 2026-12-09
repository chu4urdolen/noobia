#!/bin/sh
# Stage the companion packet on Lynx (run on Nexus). Lynx has no scp/sftp: tar over SSH.
set -eu
N=${NOOBIA:-/noobia}
S=$(mktemp -d)
trap 'rm -rf "$S"' EXIT
cp "$N"/common/autonomy/tools/count_with_me.py "$N"/common/autonomy/tools/little_bells.py \
   "$N"/common/autonomy/tools/say_it_loud.py "$N"/common/autonomy/tools/journal.py \
   "$N"/common/autonomy/journal_db.py "$S"/
cd "$N"/lynx/tools/companions
cp my_windows.py bedtime.py walk_diary.py lynx_key_sense.py lynx-key-sense.initd lynx-little-bells.initd \
   lynx-wink merge_patterns.py patterns-companions.json install.sh SHA256SUMS "$S"/
(cd "$S" && sha256sum -c --quiet SHA256SUMS)
tar -C "$S" -cf - . | ssh -p 2222 -o BatchMode=yes -o ConnectTimeout=10 root@192.168.100.107 \
   'mkdir -p /root/packet-companions && chmod 700 /root/packet-companions && tar -xf - -C /root/packet-companions && ls /root/packet-companions | wc -l'
