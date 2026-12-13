#!/bin/sh
# callclerk Asterisk bridge. Config is rendered by call-api into /rendered (from the web console).
# This script copies it in, starts Asterisk, and reloads whenever the rendered files change.
# No Docker socket, no secrets in the image.
set -e
SRC=/rendered
apply() {
  for f in pjsip.conf extensions.conf manager.conf rtp.conf; do
    [ -f "$SRC/$f" ] && cp "$SRC/$f" /etc/asterisk/$f
  done
  if grep -q AUTO_PUBLIC_IP /etc/asterisk/pjsip.conf; then
    IP=$(curl -s --max-time 8 https://api.ipify.org || true)
    if echo "$IP" | grep -Eq "^[0-9]+(\.[0-9]+){3}$"; then sed -i "s/AUTO_PUBLIC_IP/$IP/g" /etc/asterisk/pjsip.conf
    else sed -i "/AUTO_PUBLIC_IP/d" /etc/asterisk/pjsip.conf; fi
  fi
  chown asterisk:asterisk /etc/asterisk/*.conf
  chmod 640 /etc/asterisk/pjsip.conf /etc/asterisk/manager.conf 2>/dev/null || true
}
sum() { cat $SRC/*.conf 2>/dev/null | md5sum | cut -d' ' -f1; }

echo "callclerk-asterisk: waiting for config from the web console..."
while [ ! -f "$SRC/pjsip.conf" ]; do sleep 3; done
apply
mkdir -p /recordings && chown asterisk:asterisk /recordings || true
LAST=$(sum)
(
  while sleep 5; do
    NOW=$(sum)
    if [ "$NOW" != "$LAST" ]; then
      echo "callclerk-asterisk: settings changed, reloading"
      apply
      asterisk -rx "core reload" >/dev/null 2>&1 || true
      asterisk -rx "pjsip send register *all" >/dev/null 2>&1 || true
      LAST=$NOW
    fi
  done
) &
exec /usr/sbin/asterisk -f -U asterisk -G asterisk -vvv
