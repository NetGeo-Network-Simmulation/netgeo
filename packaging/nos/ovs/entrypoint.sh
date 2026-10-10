#!/bin/sh
# Userspace (netdev) Open vSwitch: a rootless container has no kernel datapath
# module, so the bridge runs the dpif-netdev datapath inside ovs-vswitchd.
# NetGeo adds a port per wired link later (ovs-vsctl add-port br0 <ifname>).
set -eu

RUN=/var/run/openvswitch
DB=/etc/openvswitch/conf.db

mkdir -p /etc/openvswitch "$RUN" /var/log/openvswitch
rm -f "$RUN"/*.pid "$RUN"/*.ctl "$RUN"/db.sock   # stale after a container restart
[ -f "$DB" ] || ovsdb-tool create "$DB" /usr/share/openvswitch/vswitch.ovsschema

ovsdb-server "$DB" --remote="punix:$RUN/db.sock" --pidfile --detach
ovs-vsctl --no-wait init
ovs-vsctl --no-wait --may-exist add-br br0 \
  -- set bridge br0 datapath_type=netdev fail_mode=standalone

# Foreground as PID 1: if the switch dies, the container exits and NetGeo sees it.
exec ovs-vswitchd --pidfile --no-chdir
