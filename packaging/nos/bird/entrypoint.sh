#!/bin/sh
# BIRD in the foreground as PID 1: if the daemon dies, the container exits and
# NetGeo sees it. NetGeo replaces /etc/bird.conf later (bird -p, then
# `birdc configure`); the control socket is pinned so birdc never has to guess.
set -eu

CONF=/etc/bird.conf
[ -s "$CONF" ] || cat > "$CONF" <<'CONFIG'
# NetGeo default: no protocols besides interface discovery until a config is pushed.
log stderr { warning, error, fatal };
protocol device { }
CONFIG

rm -f /run/bird.ctl   # stale after a container restart
exec bird -f -c "$CONF" -s /run/bird.ctl
