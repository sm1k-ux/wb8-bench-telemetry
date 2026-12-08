import time
import asyncio, csv, io, json, math, os, threading, webbrowser, paramiko, uvicorn
from fastapi import FastAPI, WebSocket, UploadFile, File
from fastapi.responses import HTMLResponse, Response

app = FastAPI(); stop_flag = False; wb_chan = None; active_wb = {"ip": "10.200.200.1", "pwd": "wirenboard"}
last_csv = {"name": "bench_log.csv", "txt": ""}
os.makedirs("wb_logs/with_prop", exist_ok=True)
os.makedirs("wb_logs/no_prop", exist_ok=True)
os.makedirs("wb_logs/cruise", exist_ok=True)
os.makedirs("wb_logs/lift", exist_ok=True)

def parse_csv_data(txt, custom_steps=None):
    rows = list(csv.DictReader(io.StringIO(txt)))
    steps, raw_rows, ser = {}, [], {"t":[],"tg":[],"th":[],"cu":[],"ef":[],"ga":[],"rp":[],"vl":[],"gl":[],"gt":[],"rl":[],"rt":[],"cl":[],"ct":[]}
    mt = mc = mr = mtmp = be = mga = max_w = 0.0
    v_start = v_min = None
    best_pt = {"ga": 0, "th": 0, "rp": 0, "ef": 0}

    for r in rows:
        try:
            ts, ph = float(r.get("Time_sec", 0)), r.get("Phase", "").strip()
            tgt = float(r.get("Target_Thrust_N") or r.get("Target_Thrust") or r.get("Target_Pct") or 0)
            thr = float(r.get("Throttle_Pct") or r.get("Actual_Pct") or 0)
            rpm = int(float(r.get("RPM", 0)))
            vlt = float(r.get("Voltage_V", 0))
            cur = float(r.get("Current_A", 0))
            th = float(r.get("Thrust_N") or r.get("Filt_Thrust") or r.get("Thrust") or 0)
            tmp = float(r.get("Temp_C", 0))
            pw = vlt * cur
            re = r.get("Efficiency_g_W")
            eff = float(re) if (re not in (None, "")) else (round((th*101.9716)/pw, 2) if (th>0.5 and pw>1.0) else 0.0)

            ser["t"].append(round(ts, 2)); ser["tg"].append(round(tgt, 2)); ser["th"].append(round(th, 2))
            ser["cu"].append(round(cur, 2)); ser["ef"].append(round(eff if th>0.5 else 0.0, 2))
            ser["ga"].append(round(thr, 1)); ser["rp"].append(rpm); ser["vl"].append(round(vlt, 2)); ser["gl"].append(round(float(r.get("Thr_Low_Pct") or thr), 1)); ser["gt"].append(round(float(r.get("Thr_Top_Pct") or thr), 1)); ser["rl"].append(int(float(r.get("RPM_Low") or rpm))); ser["rt"].append(int(float(r.get("RPM_Top") or 0))); ser["cl"].append(round(float(r.get("Curr_Low_A") or cur), 2)); ser["ct"].append(round(float(r.get("Curr_Top_A") or 0), 2)); raw_rows.append({"t": round(ts, 2), "ph": ph or "—", "tg": round(tgt, 1), "ga": round(thr, 1), "th": round(th, 2), "rp": rpm, "cu": round(cur, 2), "vl": round(vlt, 1), "tm": round(tmp, 1), "ef": round(eff, 2), "kl": r.get("K_Low") or "—", "gl": r.get("Thr_Low_Pct") or "", "gt": r.get("Thr_Top_Pct") or "", "rl": r.get("RPM_Low") or "", "rt": r.get("RPM_Top") or "", "cl": r.get("Curr_Low_A") or "", "ct": r.get("Curr_Top_A") or ""})

            if vlt > 10.0:
                if v_start is None: v_start = vlt
                v_min = vlt if v_min is None else min(v_min, vlt)

            mt, mc, mr, mtmp, mga, max_w = max(mt, th), max(mc, cur), max(mr, rpm), max(mtmp, tmp), max(mga, thr), max(max_w, pw)
            if th > 2.0 and cur > 1.5 and eff > best_pt["ef"]:
                best_pt = {"ga": round(thr, 1), "th": round(th, 1), "rp": rpm, "ef": round(eff, 2)}
                be = round(eff, 2)

            # Умная группировка ступеней для ЛЮБОГО режима (HOLD, PID_RUN, TEST или по шагам Target)
            is_hold = (ph == "HOLD" and tgt > 0)
            is_pid = (ph == "PID_RUN" and tgt > 0 and abs(th - tgt) <= 3.5)
            is_test = (ph == "TEST" and tgt > 0 and abs(thr - tgt) <= 1.0)
            is_dbg = (ph == "" and tgt > 0 and abs(thr - tgt) <= 1.0)
            if is_hold or is_pid or is_test or is_dbg:
                unit = "Н" if is_pid else "%"
                st = steps.setdefault((unit, round(tgt, 1)), {"thr":[],"rpm":[],"cu":[],"vl":[],"ef":[],"th":[]})
                st["thr"].append(thr); st["rpm"].append(rpm); st["cu"].append(cur); st["vl"].append(vlt); st["ef"].append(eff); st["th"].append(th)
        except Exception:
            continue

    # Если установившихся ступеней меньше 2 (например, ручной/динамический тест) — группируем по зонам газа (шаг 10%)
    if len(steps) < 2:
        steps = {}
        for i in range(len(ser["t"])):
            g = ser["ga"].at(i) if hasattr(ser["ga"], "at") else ser["ga"][i]
            if g >= 5.0:
                bucket = int(g // 10) * 10
                lbl = f"{bucket}–{bucket+10}"
                st = steps.setdefault(("%", lbl), {"thr":[],"rpm":[],"cu":[],"vl":[],"ef":[],"th":[]})
                st["thr"].append(g); st["rpm"].append(ser["rp"][i]); st["cu"].append(ser["cu"][i])
                st["vl"].append(ser["vl"][i]); st["ef"].append(ser["ef"][i]); st["th"].append(ser["th"][i])

    s_list = []
    for (u, k), v in sorted(steps.items(), key=lambda x: str(x[0][1])) if any(isinstance(x[0][1], str) for x in steps.items()) else sorted(steps.items()):
        if v["thr"]:
            avg_c = sum(v["cu"])/len(v["cu"])
            avg_th = sum(v["th"])/len(v["th"])
            s_list.append({
                "st": f"{k} {u}" if isinstance(k, str) else f"{k:g} {u}",
                "th": round(avg_th, 2),
                "thr": round(sum(v["thr"])/len(v["thr"]), 1),
                "rpm": int(sum(v["rpm"])/len(v["rpm"])),
                "cu": round(avg_c, 1),
                "vl": round(sum(v["vl"])/len(v["vl"]), 1),
                "ef": round(sum(v["ef"])/len(v["ef"]), 2),
                "na": round(avg_th / avg_c, 2) if avg_c > 0.5 else 0.0
            })

    v_sag = round(v_start - v_min, 2) if (v_start and v_min) else 0.0
    dur = round(ser["t"][-1] - ser["t"][0], 1) if len(ser["t"]) > 1 else 0.0
    insights = {
        "best": best_pt,
        "max_w": int(round(max_w)),
        "v_sag": v_sag,
        "dur": dur,
        "pts": len(ser["t"])
    }
    return {
        "steps": s_list, "raw": raw_rows,
        "series": ser,
        "kpi": {"th": round(mt, 1), "cu": round(mc, 1), "rp": mr, "ef": round(be, 2), "tm": round(mtmp, 1), "ga": round(mga, 1)},
        "insights": insights
    }

DEFAULT_CFG = {
    "motors": [
        {"id": "8017_KV120_V120", "name": "Взлётный: KV120 + V120", "mtype": "lift", "esc": 5},
        {"id": "TMotor_KV170_M260", "name": "Маршевый: T-Motor KV170 + M260", "mtype": "cruise", "esc": 8}
    ],
    "presets": [{"id": "factory_v30x12", "name": "Заводской: 2x V30x12 (20→100→20%)", "cat": "prop", "mode": "throttle", "steps": "20, 30, 40, 50, 60, 70, 80, 90, 100, 90, 80, 70, 60, 50, 40, 30, 20", "hold": 3, "max_c": 135, "max_g": 100}, 
        {"id": "p1", "name": "Взлётный: С винтом (20→100 Н)", "mtype": "lift", "cat": "prop", "steps": "20, 40, 60, 80, 100, 80, 60, 40, 20", "hold": 7, "max_c": 100},
        {"id": "p2", "name": "Взлётный: Без винта (15→40%)", "mtype": "lift", "cat": "noprop", "steps": "15, 20, 25, 30, 35, 40, 35, 30, 25, 20, 15", "hold": 5, "max_c": 15},
        {"id": "p3", "name": "Маршевый: С винтом (20→80 Н)", "mtype": "cruise", "cat": "prop", "steps": "20, 40, 60, 80, 60, 40, 20", "hold": 7, "max_c": 80},
        {"id": "p4", "name": "Маршевый: Без винта (5→30%)", "mtype": "cruise", "cat": "noprop", "steps": "5, 10, 15, 20, 25, 30, 25, 20, 15, 10, 5", "hold": 5, "max_c": 15}
    ],
    "tuning": {
        "lift": {"kp_up": 0.48, "kp_dn": 0.52, "ki_up": 0.42, "ki_dn": 0.46, "gas_min": 14.0, "slew": 18.0, "max_temp": 85.0, "min_volt": 42.0},
        "cruise": {"kp_up": 0.40, "kp_dn": 0.45, "ki_up": 0.34, "ki_dn": 0.38, "gas_min": 5.0, "slew": 55.0, "max_temp": 85.0, "min_volt": 42.0}
    }
}

@app.get("/config")
async def get_cfg():
    if os.path.exists("config.json"):
        try: return json.load(open("config.json", encoding="utf-8"))
        except Exception: pass
    json.dump(DEFAULT_CFG, open("config.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return DEFAULT_CFG

@app.post("/config")
async def save_cfg(data: dict):
    json.dump(data, open("config.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return {"ok": True}

@app.get("/", response_class=HTMLResponse)
async def home(): return open("ui.html", encoding="utf-8").read()

@app.post("/tare")
async def tare_sensor(data: dict = {}):
    ip = data.get("ip") or active_wb.get("ip") or "10.200.200.1"
    pwd = data.get("pwd") or active_wb.get("pwd") or "wirenboard"
    try:
        cl = paramiko.SSHClient(); cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        cl.connect(ip, username="root", password=pwd, timeout=4)
        _, out, _ = cl.exec_command(f"mosquitto_pub -t '/devices/stand_tare/controls/tare_seq/on' -m '{time.time()}'")
        out.channel.recv_exit_status()
        cl.close()
        return {"ok": True}
    except Exception as ex:
        return {"ok": False, "err": str(ex)}

@app.get("/download")
async def download_csv():
    if not last_csv["txt"]: return Response(content="No log yet", status_code=404)
    return Response(content=last_csv["txt"].encode("utf-8"), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={last_csv['name']}"})

@app.post("/stop")
async def st():
    global stop_flag, wb_chan
    stop_flag = True
    if wb_chan:
        try: wb_chan.send("\x03")
        except Exception: pass
    def kill_remote():
        try:
            c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            c.connect(active_wb["ip"], username="root", password=active_wb["pwd"], timeout=3)
            c.exec_command("pkill -2 -f '[p]rop_test.py' 2>/dev/null; sleep 0.4; pkill -9 -f '[p]rop_test.py' 2>/dev/null")
            c.close()
        except Exception:
            pass
    threading.Thread(target=kill_remote, daemon=True).start()
    return {"ok": 1}

@app.post("/scan_esc")
async def scan_esc(cfg: dict):
    ssh = paramiko.SSHClient(); ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cmd = "systemctl stop dronecan-bridge.service; pkill -9 -f '[p]rop_test.py' 2>/dev/null; sleep 0.6; PYTHONPATH=/usr/local/lib/python3.9/dist-packages:/usr/lib/python3/dist-packages /usr/bin/python3 /root/scan_esc.py"
    try:
        ssh.connect(cfg.get("ip","10.200.200.1"), username="root", password=cfg.get("pwd","wirenboard"), timeout=5)
        sftp = ssh.open_sftp()
        sftp.put("wb8_firmware/scan_esc.py", "/root/scan_esc.py")
        sftp.close()
        _, stdout, stderr = ssh.exec_command(cmd)
        out = stdout.read().decode("utf-8", errors="ignore")
        err = stderr.read().decode("utf-8", errors="ignore").strip()
        ssh.close()
        for line in out.splitlines():
            if line.startswith("FOUND:"):
                raw = line.replace("FOUND:", "").strip()
                items = []
                for part in raw.split(","):
                    if part.count(":") == 2:
                        idx_s, nid_s, v_s = part.split(":")
                        items.append({"idx": int(idx_s), "node": nid_s, "v": v_s})
                return {"ok": True, "escs": items}
        return {"ok": False, "err": err or out or "ESC не ответили на шине"}
    except Exception as ex:
        return {"ok": False, "err": str(ex)}

@app.post("/csv")
async def up_csv(file: UploadFile = File(...)):
    txt = (await file.read()).decode("utf-8", errors="ignore")
    last_csv["name"], last_csv["txt"] = file.filename, txt
    return parse_csv_data(txt)

@app.websocket("/ws_manual")
async def ws_manual(ws: WebSocket):
    await ws.accept()
    ssh = paramiko.SSHClient(); ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    running = False; last_state = {"k":"off","v":0,"cap":95,"kl":1.0}

    async def run_wb_loop(cfg):
        nonlocal running
        try:
            active_wb["ip"], active_wb["pwd"] = cfg["ip"], cfg["pwd"]
            ssh.connect(cfg["ip"], username="root", password=cfg["pwd"], timeout=5)
            ssh.exec_command("printf 'off|0\n' > /tmp/wb_manual_cmd.txt")
            tn = cfg.get("tune", {})
            mtype = cfg.get("mtype", "lift")
            esc_idx = int(cfg.get("esc_idx", 5))
            max_curr = float(cfg.get("max_c", 80))
            extra = f"--kp-up {tn.get('kp_up',-1)} --kp-dn {tn.get('kp_dn',-1)} --ki-up {tn.get('ki_up',-1)} --ki-dn {tn.get('ki_dn',-1)} --gas-min {tn.get('gas_min',-1)} --slew {tn.get('slew',-1)} --max-temp {tn.get('max_temp',85)} --min-volt {tn.get('min_volt',42)} --max-gas {cfg.get('max_g', -1)} --reverse {int(cfg.get('rev', 0))} --esc2-idx {int(cfg.get('esc2_idx', -1))} --k-low {float(cfg.get('k_low', 1.0))}"
            cmd = f"/root/run_bench.sh --profile {mtype} --mode manual --steps 0 --hold 3600 --max-curr {max_curr} --esc-idx {esc_idx} {extra}"
            _, stdout, _ = ssh.exec_command(cmd)
            chan = stdout.channel
            man_hdr = "Time_sec,Phase,Target_Thrust_N,Throttle_Pct,RPM,Voltage_V,Current_A,Thrust_N,Torque_Nm,Temp_C,Efficiency_g_W,K_Low,Thr_Low_Pct,Thr_Top_Pct,RPM_Low,RPM_Top,Curr_Low_A,Curr_Top_A,Temp_Low_C,Temp_Top_C"
            man_lines = [man_hdr]
            last_csv["name"] = time.strftime("manual_coax_%Y%m%d_%H%M%S.csv")
            last_csv["txt"] = man_hdr + "\n"
            await ws.send_json({"log": "Ручной пульт WB8 подключён и заармирован (4 сек пауза перед стартом)."})
            while running and not chan.exit_status_ready():
                if chan.recv_ready():
                    ls = (await asyncio.to_thread(stdout.readline)).strip()
                    if ls.startswith("LIVE|"):
                        parts = ls.split("|")
                        if len(parts) >= 10:
                            _, ts_s, tg_s, th_s, cu_s, ga_s, rp_s, vl_s, tm_s, ef_s = parts[:10]
                            rp1 = int(float(parts[10])) if len(parts)>10 else int(float(rp_s))
                            cu1 = float(parts[11]) if len(parts)>11 else float(cu_s)
                            tm1 = float(parts[12]) if len(parts)>12 else float(tm_s)
                            rp2 = int(float(parts[13])) if len(parts)>13 else 0
                            cu2 = float(parts[14]) if len(parts)>14 else 0.0
                            tm2 = float(parts[15]) if len(parts)>15 else 0.0
                            ga_f = float(ga_s)
                            kl_f = float(last_state.get("kl", 0.0))
                            g_low = round(max(0.0, min(100.0, ga_f + kl_f * ((ga_f / 50.0) ** 1.6))), 1)
                            ph_str = "MAN_PID" if last_state.get("k") == "thrust" else ("MAN_THR" if last_state.get("k") == "throttle" else "MAN_IDLE")
                            man_lines.append(f"{float(ts_s):.2f},{ph_str},{float(tg_s):.1f},{ga_f:.1f},{int(float(rp_s))},{float(vl_s):.2f},{float(cu_s):.2f},{float(th_s):.2f},0.0,{float(tm_s):.1f},{float(ef_s):.2f},{kl_f:.2f},{g_low:.1f},{ga_f:.1f},{rp1},{rp2},{cu1:.2f},{cu2:.2f},{tm1:.1f},{tm2:.1f}")
                            last_csv["txt"] = "\n".join(man_lines) + "\n"
                            qtel={}
                            for _pt in parts[16:]:
                                if _pt.startswith("QTEL:"):
                                    for _it in _pt[5:].split(","):
                                        if _it.count(":")==3: _qi,_qr,_qc,_qt=_it.split(":"); qtel[_qi]={"rp":int(float(_qr)),"cu":float(_qc),"tm":float(_qt)}
                            g_low_live=round(float(parts[16]),1) if (len(parts)>16 and not parts[16].startswith("QTEL:")) else g_low; g_top_live=round(float(parts[17]),1) if (len(parts)>17 and not parts[17].startswith("QTEL:")) else ga_f; await ws.send_json({"t":float(ts_s),"tg":float(tg_s),"th":float(th_s),"cu":float(cu_s),"ga":g_top_live,"ga_low":g_low_live,"rp":int(float(rp_s)),"vl":float(vl_s),"tm":float(tm_s),"ef":float(ef_s),"rp1":rp1,"cu1":cu1,"tm1":tm1,"rp2":rp2,"cu2":cu2,"tm2":tm2,"qtel":qtel})
                    elif ls:
                        await ws.send_json({"log": ls})
                await asyncio.sleep(0.02)
        except Exception as ex:
            try: await ws.send_json({"log": f"Ручной режим завершён: {ex}", "stopped": 1})
            except Exception: pass
        finally:
            running = False
            try: ssh.close()
            except Exception: pass

    try:
        while True:
            msg = await ws.receive_json()
            act = msg.get("act")
            if act == "connect" and not running:
                running = True
                asyncio.create_task(run_wb_loop(msg))
            elif act == "quad" and running:
                try: last_state.update({"k":"quad","v":0}); ssh.exec_command(f"printf 'quad|{msg.get('pairs','')}\n' > /tmp/wb_manual_cmd.txt")
                except Exception: pass
            elif act == "cmd" and running:
                try:
                    k, v, cap = msg.get("kind", "off"), float(msg.get("val", 0)), float(msg.get("cap", 95))
                    kl = float(msg.get("k_low", last_state.get("kl", 1.0)))
                    last_state.update({"k": k, "v": v, "cap": cap, "kl": kl})
                    ssh.exec_command(f"printf '{k}|{v}|{cap}|{kl}\n' > /tmp/wb_manual_cmd.txt")
                except Exception:
                    pass
            elif act == "klow" and running:
                try:
                    kl = float(msg.get("k_low", 1.0))
                    last_state["kl"] = kl
                    ssh.exec_command(f"printf '{last_state.get('k','off')}|{last_state.get('v',0)}|{last_state.get('cap',95)}|{kl}\n' > /tmp/wb_manual_cmd.txt")
                except Exception:
                    pass
            elif act == "disconnect":
                running = False
                def kill_man():
                    try:
                        c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                        c.connect(active_wb["ip"], username="root", password=active_wb["pwd"], timeout=3)
                        c.exec_command("pkill -2 -f '[p]rop_test.py' 2>/dev/null; sleep 0.3; pkill -9 -f '[p]rop_test.py' 2>/dev/null")
                        c.close()
                    except Exception: pass
                threading.Thread(target=kill_man, daemon=True).start()
                await ws.send_json({"log": "Ручной пульт отключён, мотор остановлен.", "stopped": 1})
    except Exception:
        running = False
        try:
            c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            c.connect(active_wb["ip"], username="root", password=active_wb["pwd"], timeout=3)
            c.exec_command("pkill -2 -f '[p]rop_test.py' 2>/dev/null")
            c.close()
        except Exception: pass

@app.websocket("/ws")
async def ws_ep(ws: WebSocket):
    global stop_flag, wb_chan
    await ws.accept()
    cfg = json.loads(await ws.receive_text())
    print(">>> WS START CFG:", cfg, flush=True)
    src, cat, m, mtype = cfg.get("src","sim"), cfg.get("cat","prop"), cfg.get("mode","thrust"), cfg.get("mtype","cruise")
    esc_idx = int(cfg.get("esc_idx", 7))
    motor_name = cfg.get("motor", "8017_KV120").replace(" ", "_")
    raw_steps = [9999.0 if x.strip().upper()=="MAX" else float(x.strip()) for x in cfg.get("steps","20,40,60,80,60,40,20").split(",") if x.strip()]
    plan = raw_steps if raw_steps else [20.0, 40.0, 60.0, 80.0]
    hold_sec = max(1.0, float(cfg.get("hold", 2.0)))
    max_curr = float(cfg.get("max_c", 50.0))
    stop_flag = False
    if src == "sim":
        t = ct = 0.0; tmp = 35.0; rows_buf = []; alarm_msg = ""
        ticks_per_step = int(hold_sec / 0.05)
        for i, tgt in enumerate(plan):
            if stop_flag: break
            for _ in range(ticks_per_step):
                if stop_flag: break
                t += 0.05
                if cat in ("noprop", "pid_debug"):
                    tn = min(100.0, max(0.0, tgt)); ct = 0.0; tp = tn
                    rpm = int(180 + (tp / 100.0) * 6200 + math.cos(t * 9) * 20)
                    cur = round(0.8 + (tp / 100.0) * 4.5, 2)
                    vlt = 56.8 - cur * 0.03; tmp += cur * 0.001
                else:
                    tn = tgt*0.8 if m=="throttle" else tgt
                    ct = max(0.0, ct+(tn-ct)*0.22+math.sin(t*11)*0.38)
                    tp = min(100.0, 10+(ct/80)*72); rpm = int(1400+(ct/80)*4700); cur = 3.2+((ct/80)**1.48)*38.0; vlt = 56.4-cur*0.045; tmp += cur*0.003-0.015
                if cur > max_curr:
                    stop_flag = True; alarm_msg = f"ОТСЕЧКА ПО ТОКУ! {cur:.1f} А > {max_curr:.1f} А"; break
                ef = round((ct*101.97)/(vlt*cur) if cur>1 else 0, 2)
                rows_buf.append(f"{t:.2f},PID_RUN,{tn:.1f},{tp:.1f},{rpm},{vlt:.2f},{cur:.2f},{ct:.2f},{ef},{tmp:.1f}")
                await ws.send_json({"s":f"[SIM] Шаг {i+1}/{len(plan)} ({tgt:g} {'%' if m=='throttle' else 'Н'})","t":round(t,2),"tg":round(tn,1),"th":round(ct,2),"cu":round(cur,2),"ga":round(tp,1),"rp":rpm,"vl":round(vlt,2),"tm":round(tmp,1),"ef":ef})
                await asyncio.sleep(0.04)
        csv_txt = "Time_sec,Phase,Target_Thrust_N,Throttle_Pct,RPM,Voltage_V,Current_A,Thrust_N,Efficiency_g_W,Temp_C\n" + "\n".join(rows_buf)
        last_csv["name"], last_csv["txt"] = f"sim_{mtype}_{cat}_{motor_name}_idx{esc_idx}.csv", csv_txt
        parsed = parse_csv_data(csv_txt, plan)
        await ws.send_json({"done":1,"stop":stop_flag,"alarm":alarm_msg,"full":parsed})
    else:
        ssh = paramiko.SSHClient(); ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            steps_arg = ",".join(str(x) for x in plan)
            mode_arg = "pid_debug" if (cat == "pid_debug" and float(cfg.get("max_g", -1)) < 0) else ("throttle" if (cat == "noprop" or m == "throttle") else "thrust")
            runner_sh = "#!/bin/sh\nsystemctl stop dronecan-bridge.service\npkill -9 -f '[b]ench_test.py' 2>/dev/null\npkill -9 -f '[t]hrust_test.py' 2>/dev/null\npkill -9 -f '[p]rop_test.py' 2>/dev/null\nsleep 0.8\nexport PYTHONPATH=/usr/local/lib/python3.9/dist-packages:/usr/lib/python3/dist-packages\nexec /usr/bin/python3 -u /root/prop_test.py \"$@\"\n"
            await ws.send_json({"log": f"Подключаюсь к WB8 ({cfg['ip']})..."})
            active_wb["ip"], active_wb["pwd"] = cfg["ip"], cfg["pwd"]
            ssh.connect(cfg["ip"], username="root", password=cfg["pwd"], timeout=5)
            sftp_init = ssh.open_sftp()
            with sftp_init.open("/root/run_bench.sh", "w") as rf:
                rf.write(runner_sh)
            sftp_init.chmod("/root/run_bench.sh", 0o755)
            sftp_init.close()

            tn = cfg.get("tune", {})
            extra_flags = f"--kp-up {tn.get('kp_up',-1)} --kp-dn {tn.get('kp_dn',-1)} --ki-up {tn.get('ki_up',-1)} --ki-dn {tn.get('ki_dn',-1)} --gas-min {tn.get('gas_min',-1)} --slew {tn.get('slew',-1)} --max-temp {tn.get('max_temp',85)} --min-volt {tn.get('min_volt',42)} --max-gas {cfg.get('max_g', -1)} --reverse {int(cfg.get('rev', 0))} --esc2-idx {int(cfg.get('esc2_idx', -1))} --k-low {float(cfg.get('k_low', 1.0))}"
            cmd = f"/root/run_bench.sh --profile {mtype} --mode {mode_arg} --steps {steps_arg} --hold {hold_sec} --max-curr {max_curr} --esc-idx {esc_idx} {extra_flags}"
            print(">>> RUNNING CLEAN WRAPPER:", cmd, flush=True)
            stdin, stdout, stderr = ssh.exec_command(cmd)
            chan = stdout.channel
            wb_chan = chan
            err_buf = []
            while True:
                if chan.recv_ready():
                    line = await asyncio.to_thread(stdout.readline)
                    ls = line.strip()
                    if ls.startswith("LIVE|"):
                        parts = ls.split("|")
                        if len(parts) >= 10:
                            _, ts_s, tg_s, th_s, cu_s, ga_s, rp_s, vl_s, tm_s, ef_s = parts[:10]
                            try:
                                await ws.send_json({"s":"[WB8 LIVE]","t":float(ts_s),"tg":float(tg_s),"th":float(th_s),"cu":float(cu_s),"ga":float(ga_s),"rp":int(float(rp_s)),"vl":float(vl_s),"tm":float(tm_s),"ef":float(ef_s),"rp1":int(float(parts[10])) if len(parts)>10 else int(float(rp_s)),"cu1":float(parts[11]) if len(parts)>11 else float(cu_s),"tm1":float(parts[12]) if len(parts)>12 else float(tm_s),"rp2":int(float(parts[13])) if len(parts)>13 else 0,"cu2":float(parts[14]) if len(parts)>14 else 0.0,"tm2":float(parts[15]) if len(parts)>15 else 0.0})
                            except Exception: pass
                    elif ls:
                        try: await ws.send_json({"log": ls})
                        except Exception: pass
                    continue
                if chan.recv_stderr_ready():
                    eline = await asyncio.to_thread(stderr.readline)
                    if eline.strip():
                        err_buf.append(eline.strip())
                    continue
                if chan.exit_status_ready():
                    break
                await asyncio.sleep(0.05)
            rc = chan.recv_exit_status()
            if rc != 0 and err_buf and not stop_flag:
                await ws.send_json({"done":1,"stop":1,"log":"Ошибка на WB8: " + " | ".join(err_buf)[-200:]})
                ssh.close(); return
            sftp = ssh.open_sftp()
            files = [f for f in sftp.listdir_attr("/root/bench_logs") if f.filename.endswith(".csv")]
            if files:
                latest = max(files, key=lambda x: x.st_mtime).filename
                sub_dir = f"{mtype}/{cat}"
                latest_tagged = f"{mtype}_{cat}_{motor_name}_idx{esc_idx}_{latest}"
                lp = os.makedirs(os.path.join("wb_logs", sub_dir), exist_ok=True); lp = os.path.join("wb_logs", sub_dir, latest_tagged)
                sftp.get(f"/root/bench_logs/{latest}", lp)
                raw_txt = open(lp, encoding="utf-8", errors="ignore").read()
                last_csv["name"], last_csv["txt"] = latest_tagged, raw_txt
                parsed = parse_csv_data(raw_txt, plan)
                await ws.send_json({"done":1,"stop":stop_flag,"full":parsed,"name":latest_tagged})
            else:
                await ws.send_json({"done":1,"stop":stop_flag,"log":"CSV не найден в /root/bench_logs"})
            sftp.close()
        except Exception as ex:
            import traceback; traceback.print_exc()
            await ws.send_json({"done":1,"stop":1,"log":f"Ошибка SSH: {ex}"})
        finally:
            wb_chan = None; ssh.close()

threading.Timer(0.8, lambda: webbrowser.open("http://127.0.0.1:8090")).start()
uvicorn.run(app, host="127.0.0.1", port=8090, log_level="warning")
