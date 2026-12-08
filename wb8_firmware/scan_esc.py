import os, time, serial, dronecan

try:
    s = serial.Serial("/dev/ttyACM0", 1000000, timeout=0.1)
    s.write(b"\r\rC\r"); time.sleep(0.2); s.close()
except Exception:
    pass

n = dronecan.make_node("/dev/ttyACM0", node_id=126, bitrate=1000000, baudrate=1000000)
dronecan.load_dsdl()

nodes = {}       # nid -> {"idx": None, "v": None, "name": ""}
esc_by_idx = {}  # idx -> nid

def on_esc(e):
    nid = e.transfer.source_node_id
    idx = int(e.message.esc_index)
    vlt = round(float(e.message.voltage), 1)
    info = nodes.setdefault(nid, {"idx": idx, "v": f"{vlt}V", "name": ""})
    info["idx"] = idx
    if vlt > 1.0:
        info["v"] = f"{vlt}V"
    esc_by_idx[idx] = nid

def on_node(e):
    nid = e.transfer.source_node_id
    if nid == 126:
        return
    nodes.setdefault(nid, {"idx": None, "v": "online", "name": ""})

n.add_handler(dronecan.uavcan.equipment.esc.Status, on_esc)
n.add_handler(dronecan.uavcan.protocol.NodeStatus, on_node)

t0 = time.time()
while time.time() - t0 < 2.8:
    try:
        n.spin(0.05)
    except Exception:
        pass

# Для узлов без esc.Status запрашиваем GetNodeInfo и параметр esc_index
for nid, info in list(nodes.items()):
    done = {"flag": False}
    def on_info(e, _info=info, _done=done):
        if e and e.response:
            nm = bytes(e.response.name).decode("utf-8", errors="ignore").strip("\x00 ")
            if nm:
                _info["name"] = nm
        _done["flag"] = True
    try:
        n.request(dronecan.uavcan.protocol.GetNodeInfo.Request(), nid, on_info, priority=16)
        ts = time.time()
        while not done["flag"] and time.time() - ts < 0.35:
            n.spin(0.02)
    except Exception:
        pass

    if info["idx"] is None:
        for pname in ("esc_index", "ESC_INDEX", "esc_id", "motor_index"):
            pdone = {"flag": False}
            def on_param(e, _info=info, _pdone=pdone):
                if e and e.response and hasattr(e.response, "value"):
                    v = getattr(e.response.value, "integer_value", None)
                    if v is not None and v >= 0:
                        _info["idx"] = int(v)
                _pdone["flag"] = True
            try:
                req = dronecan.uavcan.protocol.param.GetSet.Request(name=pname)
                n.request(req, nid, on_param, priority=16)
                ts = time.time()
                while not pdone["flag"] and time.time() - ts < 0.25:
                    n.spin(0.02)
            except Exception:
                pass
            if info["idx"] is not None:
                break

items = []
for nid, info in sorted(nodes.items()):
    idx_val = info["idx"] if info["idx"] is not None else nid
    tag = info["v"]
    if info["name"]:
        tag = f"{tag} {info['name']}"
    items.append(f"{idx_val}:{nid}:{tag}")

print("FOUND:" + ",".join(items), flush=True)
os._exit(0)
