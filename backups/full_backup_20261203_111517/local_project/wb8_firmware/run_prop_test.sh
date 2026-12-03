#!/bin/bash
systemctl stop dronecan-bridge.service
pkill -9 -f "[b]ench_test.py" 2>/dev/null
pkill -9 -f "[t]hrust_test.py" 2>/dev/null
pkill -9 -f "[p]id_debug.py" 2>/dev/null
pkill -9 -f "[p]rop_test.py" 2>/dev/null
sleep 0.5
python3 -u /root/prop_test.py
