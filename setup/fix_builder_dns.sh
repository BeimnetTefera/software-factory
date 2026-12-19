#!/usr/bin/env bash
# Second one-time fix for the wall (Day 5). Run once:  sudo bash setup/fix_builder_dns.sh
#
# Why: in WSL, /etc/resolv.conf (where Linux finds its DNS server) is a link to /mnt/wsl/resolv.conf. After
# make_builder_user.sh closed /mnt to "builder", builder could not look up any host name, so Pi said "fetch failed".
# Fix: /etc/resolv.conf becomes a real copy, and WSL is told not to put the link back at the next start.
# Undo: sudo rm /etc/resolv.conf && remove the [network] lines from /etc/wsl.conf, then "wsl --shutdown" in Windows.
set -euo pipefail
if [ -L /etc/resolv.conf ]; then
  cp --remove-destination "$(readlink -f /etc/resolv.conf)" /etc/resolv.conf
fi
chmod 644 /etc/resolv.conf
if ! grep -q '^generateResolvConf' /etc/wsl.conf 2>/dev/null; then
  printf '\n[network]\ngenerateResolvConf = false\n' >> /etc/wsl.conf
fi
sudo -u builder getent hosts generativelanguage.googleapis.com >/dev/null && echo "done: builder can look up hosts" || echo "builder still can't look up hosts"
