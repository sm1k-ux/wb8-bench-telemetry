import asyncio, csv, io, json, math, os, threading, webbrowser, paramiko, uvicorn
from fastapi import FastAPI, WebSocket, UploadFile, File
from fastapi.responses import HTMLResponse

app = FastAPI(); stop_flag = False; wb_chan = None
os.makedirs("wb_logs", exist_ok=True)

def parse_csv_data(txt):
    rows = list(csv.DictReader(io.StringIO(txt)))
    steps, ser = {}, {"t":[],"tg":[],"th":[],"cu":[],"ef":[]}
    mt = mc = mr = mtmp = be = 0.0
    for r in rows:
        try:
            ts = float(r.get("Time_sec", 0))
            ph = r.get("Phase", "").strip()
            # Поддерживаем оба формата колонок (проценты газа и тягу в Н)
            tgt = float(r.get("Target_Thrust_N") or r.get("Target_Pct") or 0)
            act_pct = float(r.get("Actual_Pct") or r.get("Throttle_Pct") or tgt)
            rpm = int(float(r.get("RPM", 0)))
            vlt = float(r.get("Voltage_V", 0))
            cur = float(r.get("Current_A", 0))
            th = float(r.get("Thrust_N") if r.get("Thrust_N") is not None else (r.get("Thrust") or 0))
            tmp = float(r.get("Temp_C", 0))
            eff_raw = r.get("Efficiency_g_W")
            if eff_raw is not None and eff_raw != "":
                eff = float(eff_raw)
            else:
                eff = round((th * 101.9716) / (vlt * cur), 2) if (th > 1.0 and vlt * cur > 1.0) else 0.0

            ser["t"].append(round(ts, 2))
            ser["tg"].append(round(tgt, 2))
            ser["th"].append(round(th, 2))
            ser["cu"].append(round(cur, 2))
            ser["ef"].append(round(eff, 2))

            mt, mc, mr, mtmp = max(mt, th), max(mc, cur), max(mr, rpm), max(mtmp, tmp)
            if th > 2.0:
                be = max(be, eff)

            # Группируем ступени: если есть фаза HOLD/PID_RUN — берём её, иначе берём установившиеся точки (где Actual ~ Target)
            is_steady = (ph in ("HOLD", "PID_RUN")) or (ph == "" and abs(act_pct - tgt) <= 0.5)
            if is_steady and tgt > 0:
                unit = "%" if "Target_Pct" in r else " Н"
                key = (round(tgt, 1), unit)
                st = steps.setdefault(key, {"thr":[],"rpm":[],"cu":[],"vl":[],"ef":[],"th":[]})
                st["thr"].append(act_pct); st["rpm"].append(rpm); st["cu"].append(cur); st["vl"].append(vlt); st["ef"].append(eff); st["th"].append(th)
        except Exception:
            continue

    s_list = []
    for (k, unit), v in sorted(steps.items()):
        if v["thr"]:
            s_list.append({
                "st": f"{k:g}{unit}",
                "thr": round(sum(v["thr"])/len(v["thr"]), 1),
                "rpm": int(sum(v["rpm"])/len(v["rpm"])),
                "cu": round(sum(v["cu"])/len(v["cu"]), 1),
                "vl": round(sum(v["vl"])/len(v["vl"]), 1),
                "ef": round(sum(v["ef"])/len(v["ef"]), 2),
                "th": round(sum(v["th"])/len(v["th"]), 2),
            })
    kpi = {"th": round(mt, 2), "cu": round(mc, 1), "rpm": mr, "ef": round(be, 2), "tmp": round(mtmp, 1)}
    return {"kpi": kpi, "steps": s_list, "series": ser}

@app.get("/", response_class=HTMLResponse)
async def home(): return open("ui.html", encoding="utf-8").read()

@app.post("/stop")
async def st():
    global stop_flag, wb_chan
    stop_flag = True
    if wb_chan:
        try: wb_chan.send("\x03")
        except Exception: pass
    return {"ok": 1}

@app.post("/csv")
async def up_csv(file: UploadFile = File(...)):
    txt = (await file.read()).decode("utf-8", errors="ignore")
    return parse_csv_data(txt)

@app.websocket("/ws")
async def ws_ep(ws: WebSocket):
    global stop_flag, wb_chan
    await ws.accept()
    cfg = json.loads(await ws.receive_text())
    src, m = cfg.get("src","sim"), cfg.get("mode","thrust")
    raw_steps = [float(x.strip()) for x in cfg.get("steps","20,40,60,80,60,40,20").split(",") if x.strip()]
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
                t += 0.05; tn = tgt*0.8 if m=="throttle" else tgt
                ct = max(0.0, ct+(tn-ct)*0.22+math.sin(t*11)*0.38)
                tp = min(100.0, 10+(ct/80)*72); rpm = int(1400+(ct/80)*4700); cur = 3.2+((ct/80)**1.48)*38.0; vlt = 56.4-cur*0.045; tmp += cur*0.003-0.015
                if cur > max_curr:
                    stop_flag = True; alarm_msg = f"ОТСЕЧКА ПО ТОКУ! {cur:.1f} А > {max_curr:.1f} А"; break
                ef = round((ct*101.97)/(vlt*cur) if cur>1 else 0, 2)
                rows_buf.append(f"{t:.2f},PID_RUN,{tn:.1f},{tp:.1f},{rpm},{vlt:.2f},{cur:.2f},{ct:.2f},{ef},{tmp:.1f}")
                await ws.send_json({"s":f"[SIM] Шаг {i+1}/{len(plan)} ({tgt:g} {'%' if m=='throttle' else 'Н'})","t":round(t,2),"tg":round(tn,1),"th":round(ct,2),"cu":round(cur,2),"rp":rpm,"vl":round(vlt,2),"tm":round(tmp,1),"ef":ef})
                await asyncio.sleep(0.04)
        csv_txt = "Time_sec,Phase,Target_Thrust_N,Throttle_Pct,RPM,Voltage_V,Current_A,Thrust_N,Efficiency_g_W,Temp_C\n" + "\n".join(rows_buf)
        await ws.send_json({"done":1,"stop":stop_flag,"alarm":alarm_msg,"table":parse_csv_data(csv_txt)["steps"]})
    else:
        ssh = paramiko.SSHClient(); ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            script_name = "/root/thrust_test.py" if m == "thrust" else "/root/prop_test.py"
            cmd = f"systemctl stop dronecan-bridge.service; pkill -9 -f bench_test.py 2>/dev/null; pkill -9 -f thrust_test.py 2>/dev/null; pkill -9 -f prop_test.py 2>/dev/null; sleep 0.5; python3 -u {script_name}"
            await ws.send_json({"log":f"Подключаюсь к WB8 ({cfg['ip']})..."})
            ssh.connect(cfg["ip"], username="root", password=cfg["pwd"], timeout=5)
            chan = ssh.get_transport().open_session(); chan.get_pty()
            chan.exec_command(cmd)
            wb_chan = chan
            while not chan.exit_status_ready():
                if chan.recv_ready():
                    txt = chan.recv(1024).decode("utf-8", errors="ignore").strip()
                    if txt: await ws.send_json({"log": txt.splitlines()[-1]})
                await asyncio.sleep(0.08)
            sftp = ssh.open_sftp()
            files = [f for f in sftp.listdir_attr("/root/bench_logs") if f.filename.endswith(".csv")]
            if files:
                latest = max(files, key=lambda x: x.st_mtime).filename
                lp = os.path.join("wb_logs", latest)
                sftp.get(f"/root/bench_logs/{latest}", lp)
                parsed = parse_csv_data(open(lp, encoding="utf-8", errors="ignore").read())
                await ws.send_json({"done":1,"stop":stop_flag,"full":parsed,"name":latest})
            else:
                await ws.send_json({"done":1,"stop":stop_flag,"log":"CSV не найден в /root/bench_logs"})
            sftp.close()
        except Exception as ex:
            await ws.send_json({"done":1,"stop":1,"log":f"Ошибка SSH: {ex}"})
        finally:
            wb_chan = None; ssh.close()

threading.Timer(0.8, lambda: webbrowser.open("http://127.0.0.1:8090")).start()
uvicorn.run(app, host="127.0.0.1", port=8090, log_level="warning")
