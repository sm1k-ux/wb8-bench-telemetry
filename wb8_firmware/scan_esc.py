import os, time, serial, dronecan
try:
    s = serial.Serial("/dev/ttyACM0", 1000000, timeout=0.1)
    s.write(b"\\r\\rC\\r"); time.sleep(0.15); s.close()
except Exception:
    pass
n = dronecan.make_node("/dev/ttyACM0", node_id=126, bitrate=1000000, baudrate=1000000)
dronecan.load_dsdl()
found = {}
def cb(e):
    found.update({e.message.esc_index: (e.transfer.source_node_id, round(e.message.voltage, 1))})
n.add_handler(dronecan.uavcan.equipment.esc.Status, cb)
t0 = time.time()
while time.time() - t0 < 2.2:
    try: n.spin(0.05)
    except Exception: pass
items = []
for k, val in sorted(found.items()):
    nid, vlt = val
    items.append(f"{k}:{nid}:{vlt}V")
print("FOUND:" + ",".join(items), flush=True)
os._exit(0)
