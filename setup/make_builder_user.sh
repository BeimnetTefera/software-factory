#!/usr/bin/env bash
# One-time setup of the wall around Pi (Day 5, decision D6: separate Linux user). Run once:  sudo bash setup/make_builder_user.sh
#
# What it does, and why:
#  1. A user "builder" that Pi runs as. It is NOT in your group, so it can't open your home (750) or anything you own.
#  2. /mnt becomes 750, group = your group. The Windows drive (/mnt/c) ignores Linux permissions: every file there,
#     .env with all keys included, is readable by EVERY Linux user. Closing /mnt is the only way to keep builder out.
#     Undo:  sudo chmod 755 /mnt
#  3. /home/builder/work: where Pi writes each product. Group = your group, setgid, 2770, so the harness (you) can
#     read and commit what Pi wrote, and builder can't reach anything of yours.
#  4. Node + Pi copied to /opt/node (your copy is inside your home, which builder can't enter).
#  5. sudoers: you may run commands as builder (only as builder) without a password, and GEMINI_API_KEY may pass
#     through. Pi needs a model key to work; this is the only secret it gets.
set -euo pipefail
ME="${SUDO_USER:?run with sudo}"
NODE_SRC="$(ls -d /home/$ME/.nvm/versions/node/v* | sort -V | tail -1)"

id builder >/dev/null 2>&1 || useradd -m -s /bin/bash builder
if id -nG builder | tr ' ' '\n' | grep -qx "$ME"; then echo "builder must not be in group $ME"; exit 1; fi

chgrp "$ME" /mnt && chmod 750 /mnt

chgrp "$ME" /home/builder && chmod 750 /home/builder
mkdir -p /home/builder/work
chown builder:"$ME" /home/builder/work && chmod 2770 /home/builder/work

rm -rf /opt/node && cp -a "$NODE_SRC" /opt/node && chown -R root:root /opt/node && chmod -R a+rX /opt/node

cat > /etc/sudoers.d/harness-builder <<EOF
$ME ALL=(builder) NOPASSWD: ALL
Defaults>builder env_keep += "GEMINI_API_KEY"
EOF
chmod 440 /etc/sudoers.d/harness-builder
visudo -c -f /etc/sudoers.d/harness-builder

echo "done: builder=$(id builder), /mnt=$(stat -c '%A %G' /mnt), node=$(/opt/node/bin/node -v)"
