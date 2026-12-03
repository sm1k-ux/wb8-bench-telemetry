#!/bin/sh
systemctl stop dronecan-bridge.service
pkill -9 -f '[b]ench_test.py' 2>/dev/null
pkill -9 -f '[t]hrust_test.py' 2>/dev/null
pkill -9 -f '[p]rop_test.py' 2>/dev/null
sleep 0.8
export PYTHONPATH=/usr/local/lib/python3.9/dist-packages:/usr/lib/python3/dist-packages
exec /usr/bin/python3 -u /root/prop_test.py "$@"
