import asyncio, csv, io, json, math, os, threading, webbrowser, paramiko, uvicorn
from fastapi import FastAPI, WebSocket, UploadFile, File
from fastapi.responses import HTMLResponse, Response

app = FastAPI(); stop_flag = False; wb_chan = None; last_csv = {"name": "bench_log.csv", "txt": ""}
os.makedirs("wb_logs", exist_ok=True)

def parse_csv_data(txt, custom_steps=None):
    rows = list(csv.DictReader(io.StringIO(txt)))
    steps, ser = {}, {"t":[],"tg":[],"th":[],"cu":[],"ef":[],"ga":[]}
    mt = mc = mr = mtmp = be = mga = 0.0
    for r in rows:
        try:
            ts, ph = float(r.get("Time_sec", 0)), r.get("Phase", "")
            tgt = float(r.get("Target_Thrust_N") or r.get("Target_Thrust") or r.get("Target_Pct") or 0)
            thr = float(r.get("Throttle_Pct") or r.get("Actual_Pct") or 0)
            rpm, vlt, cur = int(float(r.get("RPM", 0))), float(r.get("Voltage_V", 0)), float(r.get("Current_A", 0))
            th = float(r.get("Thrust_N") or r.get("Filt_Thrust") or r.get("Thrust") or 0)
            tmp = float(r.get("Temp_C", 0))
            re = r.get("Efficiency_g_W")
            eff = float(re) if (re not in (None, "")) else (round((th*101.9716)/(vlt*cur), 2) if (th>0.5 and vlt*cur>1.0) else 0.0)
            ser["t"].append(round(ts, 2)); ser["tg"].append(round(tgt, 2)); ser["th"].append(round(th, 2))
            ser["cu"].append(round(cur, 2)); ser["ef"].append(round(eff if th>0.5 else 0.0, 2)); ser["ga"].append(round(thr, 1))
            mt, mc, mr, mtmp, mga = max(mt, th), max(mc, cur), max(mr, rpm), max(mtmp, tmp), max(mga, thr)
            if th > 1.0: be = max(be, eff)
            is_h, is_p = (ph == "HOLD" and tgt > 0), (ph == "PID_RUN" and tgt > 0 and abs(th - tgt) <= 3.5)
            is_d = (ph == "" and r.get("Step_Idx") and int(float(r.get("Step_Idx", 0))) > 0 and abs(th - tgt) <= 3.5)
            if is_h or is_p or is_d:
                unit = "%" if is_h else "Н"
                st = steps.setdefault((unit, round(tgt, 1)), {"thr":[],"rpm":[],"cu":[],"vl":[],"ef":[]})
                st["thr"].append(thr); st["rpm"].append(rpm); st["cu"].append(cur); st["vl"].append(vlt); st["ef"].append(eff)
        except Exception: continue
    s_list = [{"st":f"{k:g} {u}","thr":round(sum(v["thr"])/len(v["thr"]),1),"rpm":int(sum(v["rpm"])/len(v["rpm"])),"cu":round(sum(v["cu"])/len(v["cu"]),1),"vl":round(sum(v["vl"])/len(v["vl"]),1),"ef":round(sum(v["ef"])/len(v["ef"]),2)} for (u,k),v in sorted(steps.items()) if v["thr"]]
    return {"steps": s_list, "series": ser, "kpi": {"th": round(mt, 1), "cu": round(mc, 1), "rp": mr, "ef": round(be, 2), "tm": round(mtmp, 1), "ga": round(mga, 1)}}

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

@app.get("/download")
async def download_csv():
    if not last_csv["txt"]:
        return Response(content="No log yet", status_code=404)
    return Response(
        content=last_csv["txt"].encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={last_csv['name']}"}
    )

@app.post("/csv")
async def up_csv(file: UploadFile = File(...)):
    txt = (await file.read()).decode("utf-8", errors="ignore")
    last_csv["name"], last_csv["txt"] = file.filename, txt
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
                await ws.send_json({"s":f"[SIM] Шаг {i+1}/{len(plan)} ({tgt:g} {'%' if m=='throttle' else 'Н'})","t":round(t,2),"tg":round(tn,1),"th":round(ct,2),"cu":round(cur,2),"ga":round(tp,1),"rp":rpm,"vl":round(vlt,2),"tm":round(tmp,1),"ef":ef})
                await asyncio.sleep(0.04)
        csv_txt = "Time_sec,Phase,Target_Thrust_N,Throttle_Pct,RPM,Voltage_V,Current_A,Thrust_N,Efficiency_g_W,Temp_C\n" + "\n".join(rows_buf)
        last_csv["name"], last_csv["txt"] = f"sim_{m}.csv", csv_txt
        await ws.send_json({"done":1,"stop":stop_flag,"alarm":alarm_msg,"table":parse_csv_data(csv_txt, plan)["steps"]})
    else:
        ssh = paramiko.SSHClient(); ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            steps_arg = ",".join(str(x) for x in plan)
            cmd = f"python3 -u /root/prop_test.py --mode {m} --steps {steps_arg} --hold {hold_sec} --max-curr {max_curr}"
            await ws.send_json({"log":f"Запуск на WB8: {cmd}"})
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
                raw_txt = open(lp, encoding="utf-8", errors="ignore").read()
                last_csv["name"], last_csv["txt"] = latest, raw_txt
                parsed = parse_csv_data(raw_txt, plan)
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
