import time

import csv

from datetime import datetime

import serial

import dronecan

import paho.mqtt.client as mqtt



PORT = "/dev/ttyACM0"

BAUDRATE = 1000000

BITRATE = 1000000

ESC_INDEX = 8

CMD_HZ = 50

LOG_INTERVAL = 0.05             # Запись в лог каждые 0.05 секунды (20 Гц)



ARM_TIME = 4.0

STEP_DURATION = 7.0             # Длительность удержания каждой ступени лесенки (7 сек)

COOLDOWN_TIME = 5.0             # Плавный сброс газа в 0% в конце теста за 5 сек



TARGET_STEPS = (20.0, 40.0, 60.0, 80.0, 60.0, 40.0, 20.0)



GAS_MIN_PCT = 5.0

GAS_MAX_PCT = 95.0              # Максимальный разрешенный газ (95%)

MAX_SLEW_RATE = 55.0            # Разгон/сброс с 5% до 60% (дельта 55%) за 1.0 сек = 55.0%/сек

THRUST_NEG_CUTOFF = -30.0



KP = 0.45                       # Коэффициент P на увеличение тяги (выход за ~6-7 сек)

KI = 0.25                       # Коэффициент I на увеличение тяги

KP_DOWN = 0.45                  # Сбалансированный отклик P при превышении тяги

KI_DOWN = 0.35                  # Сбалансированный отклик I при превышении тяги

KD = 0.00                       # Строго 0 (убираем ложные броски при отпускании датчика)

FILTER_ALPHA = 0.2



TOPIC_THRUST = "/devices/stand_tare/controls/thrust"

TOPIC_TORQUE = "/devices/stand_tare/controls/torque"



MAX_CURRENT_A = 80.0

MAX_TEMP_C = 85.0

MIN_VOLTAGE_V = 42.0



import argparse

ap = argparse.ArgumentParser()

ap.add_argument("--mode", default="thrust")

ap.add_argument("--profile", default="lift")

ap.add_argument("--steps", default="")

ap.add_argument("--hold", type=float, default=STEP_DURATION)

ap.add_argument("--max-curr", type=float, default=MAX_CURRENT_A)

ap.add_argument("--esc-idx", type=int, default=ESC_INDEX)
ap.add_argument("--kp-up", type=float, default=-1.0)
ap.add_argument("--kp-dn", type=float, default=-1.0)
ap.add_argument("--ki-up", type=float, default=-1.0)
ap.add_argument("--ki-dn", type=float, default=-1.0)
ap.add_argument("--gas-min", type=float, default=-1.0)
ap.add_argument("--slew", type=float, default=-1.0)
ap.add_argument("--max-temp", type=float, default=85.0)
ap.add_argument("--max-gas", type=float, default=-1.0)
ap.add_argument("--reverse", type=int, default=0)
ap.add_argument("--esc2-idx", type=int, default=-1)
ap.add_argument("--k-low", type=float, default=1.0)
ap.add_argument("--min-volt", type=float, default=42.0)

args, _ = ap.parse_known_args()

TEST_MODE = args.mode

MOTOR_PROFILE = args.profile

STEP_DURATION = args.hold

MAX_CURRENT_A = args.max_curr

ESC_INDEX = args.esc_idx

if args.steps.strip():

    TARGET_STEPS = tuple(9999.0 if x.strip().upper() == "MAX" else float(x) for x in args.steps.split(",") if x.strip())

if MOTOR_PROFILE == "cruise":

    GAS_MIN_PCT = 5.0

    KP_UP, KP_DN, KI_UP, KI_DN = 0.40, 0.45, 0.34, 0.38

    MAX_SLEW_RATE = 55.0

else:

    GAS_MIN_PCT = 14.0

    KP_UP, KP_DN, KI_UP, KI_DN = 0.48, 0.52, 0.42, 0.46

    MAX_SLEW_RATE = 18.0 if TEST_MODE == "throttle" else 45.0

if args.kp_up >= 0: KP_UP = args.kp_up
if args.kp_dn >= 0: KP_DN = args.kp_dn
if args.ki_up >= 0: KI_UP = args.ki_up
if args.ki_dn >= 0: KI_DN = args.ki_dn
if args.gas_min >= 0: GAS_MIN_PCT = args.gas_min
if args.slew >= 0: MAX_SLEW_RATE = args.slew
if TEST_MODE == "pid_debug":
    if MOTOR_PROFILE != "lift":
        raise RuntimeError("Режим pid_debug разрешён ТОЛЬКО для взлётного мотора (lift)!")
    GAS_MIN_PCT = 15.0
    GAS_MAX_PCT = 80.0
    MAX_SLEW_RATE = 35.0
if args.max_gas > 0: GAS_MAX_PCT = args.max_gas
MAX_TEMP_C = args.max_temp
MIN_VOLTAGE_V = args.min_volt
total_duration = (ARM_TIME + 3600.0 + COOLDOWN_TIME) if TEST_MODE == 'manual' else (ARM_TIME + (len(TARGET_STEPS) * STEP_DURATION) + COOLDOWN_TIME)
if TEST_MODE == 'manual': MAX_SLEW_RATE = 35.0



raw_thrust = 0.0

filtered_thrust = 0.0

torque_val = 0.0



def on_mqtt_msg(client, userdata, msg):

    global raw_thrust, filtered_thrust, torque_val

    try:

        v = float(msg.payload.decode())

        if msg.topic == TOPIC_THRUST:

            raw_thrust = v

            filtered_thrust = FILTER_ALPHA * v + (1.0 - FILTER_ALPHA) * filtered_thrust

        elif msg.topic == TOPIC_TORQUE:

            torque_val = v

    except ValueError:

        pass



try:

    s = serial.Serial(PORT, BAUDRATE, timeout=0.2)

    s.write(b"\r\rC\r")

    time.sleep(0.1)

    s.reset_input_buffer()

    s.reset_output_buffer()

    s.close()

    time.sleep(0.2)

except Exception as e:

    print("Pre-reset serial warning:", e)



mq = mqtt.Client()

mq.on_message = on_mqtt_msg

mq.connect("localhost", 1883, 60)

mq.subscribe([(TOPIC_THRUST, 0), (TOPIC_TORQUE, 0)])

mq.loop_start()
time.sleep(0.3)
mq.publish("/devices/stand_tare/controls/tare_seq/on", str(time.time())); mq.publish("/devices/stand_tare/controls/reset_btn", "0"); time.sleep(0.05); mq.publish("/devices/stand_tare/controls/reset_btn/on", "1")
raw_thrust = 0.0; filtered_thrust = 0.0; torque_val = 0.0



node = dronecan.make_node(PORT, node_id=126, bitrate=BITRATE, baudrate=BAUDRATE)

dronecan.load_dsdl()



ts = datetime.now().strftime("%Y%m%d_%H%M%S")

file_only = "prop_test_" + ts + ".csv"

log_name = "/root/bench_logs/" + file_only

with open("/tmp/last_prop_test.name", "w") as lf:

    lf.write(file_only)



csv_file = open(log_name, "w", newline="")

writer = csv.writer(csv_file)

writer.writerow((

    "Time_sec", "Phase", "Target_Thrust_N", "Throttle_Pct", "RPM",

    "Voltage_V", "Current_A", "Thrust_N", "Torque_Nm", "Temp_C", "Efficiency_g_W", "K_Low", "Thr_Low_Pct", "Thr_Top_Pct", "RPM_Low", "RPM_Top", "Curr_Low_A", "Curr_Top_A", "Temp_Low_C", "Temp_Top_C"

))

start_time = time.time()

phase = "INIT"

target_thrust = 0.0

target_pct = 0.0

actual_pct = 0.0

last_print = 0.0

last_log_time = 0.0

abort_reason = None
last_t = 0.0



esc_rpm = 0

esc_volt = 0.0

esc_curr = 0.0
esc_temp = 0.0
ESC2_INDEX = int(getattr(args, "esc2_idx", -1))
K_LOW = float(getattr(args, "k_low", 1.0))
esc1_rpm, esc1_curr, esc1_temp = 0, 0.0, 0.0
esc2_rpm, esc2_curr, esc2_temp = 0, 0.0, 0.0

all_esc_tel = {}
def on_status(event):
    try:
        _m = event.message
        _t = (_m.temperature - 273.15) if _m.temperature > 150 else _m.temperature
        all_esc_tel[int(_m.esc_index)] = (int(_m.rpm), round(float(_m.current), 2), round(float(_t), 1))
    except Exception: pass
    global abort_reason, esc_rpm, esc_volt, esc_curr, esc_temp, last_t, K_LOW
    global esc1_rpm, esc1_curr, esc1_temp, esc2_rpm, esc2_curr, esc2_temp
    m = event.message
    if m.esc_index not in (ESC_INDEX, ESC2_INDEX):
        return
    t_c = round(m.temperature - 273.15, 1) if m.temperature > 0 else 0.0
    v_v = round(m.voltage, 2)
    c_a = round(m.current, 2)
    if m.esc_index == ESC_INDEX:
        esc1_rpm, esc1_curr, esc1_temp = m.rpm, c_a, t_c
    else:
        esc2_rpm, esc2_curr, esc2_temp = m.rpm, c_a, t_c
    esc_volt = v_v
    if ESC2_INDEX >= 0 and ESC2_INDEX != ESC_INDEX:
        esc_curr = round(esc1_curr + esc2_curr, 2)
        esc_rpm = int((esc1_rpm + esc2_rpm) / 2) if (esc1_rpm > 0 and esc2_rpm > 0) else max(esc1_rpm, esc2_rpm)
        esc_temp = max(esc1_temp, esc2_temp)
    else:
        esc_curr, esc_rpm, esc_temp = esc1_curr, esc1_rpm, esc1_temp

    if c_a > MAX_CURRENT_A:
        abort_reason = f"Overcurrent ESC{m.esc_index}: {c_a} A > {MAX_CURRENT_A} A"
    elif t_c > MAX_TEMP_C:
        abort_reason = f"Overtemp ESC{m.esc_index}: {t_c} C > {MAX_TEMP_C} C"
    elif 0 < esc_volt < MIN_VOLTAGE_V:
        abort_reason = f"Undervoltage: {esc_volt} V < {MIN_VOLTAGE_V} V"



def maybe_log():
    global last_t

    global last_log_time, last_print

    now = time.time()

    if now - last_log_time >= LOG_INTERVAL:

        last_log_time = now

        elapsed = round(now - start_time, 2)

        rem = max(0, int(round(total_duration - elapsed)))



        power_w = esc_volt * esc_curr

        thrust_g = filtered_thrust * 101.9716

        eff_g_w = round(thrust_g / power_w, 2) if (thrust_g > 50.0 and power_w > 1.0) else 0.0



        writer.writerow((

            elapsed, phase, round(target_thrust, 1), round(actual_pct, 1), esc_rpm,

            esc_volt, esc_curr, round(filtered_thrust, 2), round(torque_val, 2), esc_temp, eff_g_w, round(K_LOW, 2), round(max(0.0, min(100.0, actual_pct + K_LOW * ((actual_pct / 50.0) ** 1.6))), 1), round(actual_pct, 1), esc1_rpm, esc2_rpm, round(esc1_curr, 2), round(esc2_curr, 2), round(esc1_temp, 1), round(esc2_temp, 1)

        ))



        csv_file.flush()
        mq.publish("/devices/stand_tare/controls/rpm", str(esc_rpm))

        mq.publish("/devices/dronecan_18_dronecan/controls/rpm", str(esc_rpm))

        mq.publish("/devices/dronecan_18_a3b_v2_5_1_7382/controls/rpm", str(esc_rpm))

        mq.publish("/devices/dronecan_18_node_18/controls/rpm", str(esc_rpm))

        if esc_volt > 0:

            mq.publish("/devices/dronecan_18_a3b_v2_5_1_7382/controls/voltage", str(esc_volt))

        if now - last_print >= 0.15:

            last_print = now

            print(f"Ost:{rem:2d}s | {phase} | Tsel:{target_thrust:5.1f} Fakt:{filtered_thrust:5.1f} | Gaz:{actual_pct:4.1f}% | {esc_rpm:5d} RPM | {eff_g_w:.3f} g/W")

            last_t = elapsed
            thr_low_v = globals().get("last_pct_low", actual_pct); thr_top_v = globals().get("last_pct_top", actual_pct); print(f"LIVE|{(last_t := elapsed):.2f}|{target_thrust:.2f}|{filtered_thrust:.2f}|{esc_curr:.2f}|{actual_pct:.1f}|{esc_rpm}|{esc_volt:.2f}|{esc_temp:.1f}|{eff_g_w:.2f}|{esc1_rpm}|{esc1_curr:.2f}|{esc1_temp:.1f}|{esc2_rpm}|{esc2_curr:.2f}|{esc2_temp:.1f}|{thr_low_v:.1f}|{thr_top_v:.1f}|QTEL:" + ",".join(f"{k}:{v[0]}:{v[1]}:{v[2]}" for k,v in sorted(all_esc_tel.items())), flush=True)


node.add_handler(dronecan.uavcan.equipment.esc.Status, on_status)

quad_targets = {}; quad_current = {}
def send_throttle_pct(pct):
    pct = max(0.0, min(100.0, float(pct)))
    try:
        node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=255))
        if quad_targets:
            max_i = max([7, ESC_INDEX] + [k for k in quad_targets.keys() if k >= 0])
            cmds = [0] * (max_i + 1)
            for idx, tgt in quad_targets.items():
                if idx < 0: continue
                cur = quad_current.get(idx, 0.0); step = MAX_SLEW_RATE / CMD_HZ
                cur = min(tgt, cur + step) if tgt > cur else max(tgt, cur - step * 1.5)
                if tgt <= 0.0 and cur < 1.0: cur = 0.0
                quad_current[idx] = cur
                cmds[idx] = int((max(0.0, min(100.0, cur)) / 100.0) * 8191) if cur > 0.0 else 0
        elif ESC2_INDEX >= 0 and ESC2_INDEX != ESC_INDEX:
            cmds = list((0,) * (max(7, ESC_INDEX, ESC2_INDEX) + 1))
            if pct > 0.0:
                cmds[ESC_INDEX] = int((max(0.0, min(100.0, pct + K_LOW * ((pct / 50.0) ** 1.6))) / 100.0) * 8191)
                cmds[ESC2_INDEX] = int((pct / 100.0) * 8191)
        else:
            raw = int((pct / 100.0) * 8191); cmds = [0] * max(8, ESC_INDEX + 1); cmds[ESC_INDEX] = raw
        node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))
    except Exception: pass

def safe_spin(dt):

    try:

        node.spin(dt)

    except Exception:

        time.sleep(dt)



try:

    print("Start boevogo testa s vintom (log 10 Hz). Log:", log_name)

    phase = "ARM"

    t0 = time.time()

    while time.time() - t0 < ARM_TIME:

        if abort_reason:

            raise RuntimeError(abort_reason)

        send_throttle_pct(0.0)

        safe_spin(1.0 / CMD_HZ)

        maybe_log()



    phase = "PID_RUN"

    integral = 0.0

    prev_error = 0.0

    last_loop_time = time.time()



    RAMP_TIME = 0.5                 # Время плавного перехода уставки вверх и вниз (0.5 сек)

    prev_goal = 0.0



    for t_goal in TARGET_STEPS:

        goal_val = float(t_goal)

        t_step = time.time()



        while time.time() - t_step < STEP_DURATION:

            step_elapsed = time.time() - t_step

            if RAMP_TIME > 0 and step_elapsed < RAMP_TIME:

                target_thrust = prev_goal + (goal_val - prev_goal) * (step_elapsed / RAMP_TIME)

            else:

                target_thrust = goal_val

            if abort_reason:

                raise RuntimeError(abort_reason)



            now = time.time()

            dt = max(now - last_loop_time, 1e-3)

            last_loop_time = now



            if filtered_thrust <= THRUST_NEG_CUTOFF:

                raise RuntimeError(f"Negative thrust cutoff: {filtered_thrust:.1f} N <= {THRUST_NEG_CUTOFF} N")



            if TEST_MODE == "manual":
                try:
                    _mp = open("/tmp/wb_manual_cmd.txt").read().strip().split("|")
                except Exception:
                    _mp = ["off", "0"]
                if len(_mp) >= 2 and _mp[0] == "thrust":
                    target_thrust = float(_mp[1])
                else:
                    target_thrust = 0.0
                    integral = 0.0
            err_val = target_thrust - filtered_thrust

            kp_cur = KP_UP if err_val >= 0 else KP_DN

            ki_cur = KI_UP if err_val >= 0 else KI_DN



            # Интеграл копится сразу в процентах газа — смена ki_cur не дает скачков при переходе через 0

            if not (actual_pct >= GAS_MAX_PCT and err_val > 0):

                if target_thrust < 9000.0: integral += ki_cur * err_val * dt

            integral = max(0.0, min(GAS_MAX_PCT - GAS_MIN_PCT, integral))



            pid_out = GAS_MIN_PCT + (kp_cur * err_val) + integral

            if TEST_MODE == "manual":
                try:
                    m_parts = open("/tmp/wb_manual_cmd.txt").read().strip().split("|")
                except Exception:
                    m_parts = ["off", "0"]
                m_kind = m_parts.pop(0) if m_parts else "off"
                m_val_str = m_parts.pop(0) if m_parts else "0"
                try: m_val = float(m_val_str)
                except Exception: m_val = 0.0
                _m_cap = float(m_parts.pop(0)) if m_parts else 95.0
                if m_parts:
                    try: K_LOW = max(0.5, min(1.5, float(m_parts.pop(0))))
                    except Exception: pass
                if m_kind == "quad":
                    quad_targets.clear()
                    for pr in m_val_str.split(","):
                        if ":" in pr: _qi, _qp = pr.split(":", 1); quad_targets[int(_qi)] = max(0.0, min(GAS_MAX_PCT, float(_qp)))
                    target_pct = max(quad_targets.values()) if quad_targets else 0.0; target_thrust = target_pct
                elif m_kind == "throttle" and m_val > 0.0:
                    quad_targets.clear(); quad_current.clear(); target_thrust = m_val; target_pct = max(0.0, min(GAS_MAX_PCT, m_val))
                elif m_kind == "thrust" and m_val > 0.5:
                    target_thrust = m_val
                    target_pct = max(GAS_MIN_PCT, min(GAS_MAX_PCT, pid_out))
                else:
                    quad_targets.clear()
                    quad_current.clear()
                    target_thrust = 0.0
                    integral = 0.0
                    target_pct = 0.0
                    actual_pct = 0.0
            elif TEST_MODE == "pid_debug":
                if -10.0 <= filtered_thrust <= 10.0:
                    integral = 0.0
                    target_pct = 15.0
                else:
                    target_pct = max(15.0, min(80.0, pid_out))
            elif TEST_MODE == "throttle":
                target_pct = max(0.0, min(GAS_MAX_PCT, target_thrust))
            else:
                if target_thrust >= 9000.0:
                    max_lim = args.max_gas if args.max_gas > 0 else 100.0
                    target_pct = max_lim
                else:
                    target_pct = max(GAS_MIN_PCT, min(GAS_MAX_PCT, pid_out))



            max_step = MAX_SLEW_RATE * dt

            diff = target_pct - actual_pct

            if abs(diff) <= max_step:

                actual_pct = target_pct

            elif diff > 0:

                actual_pct += max_step

            else:

                actual_pct -= max_step



            send_throttle_pct(actual_pct)

            safe_spin(1.0 / CMD_HZ)

            maybe_log()

        prev_goal = goal_val



    phase = "COOLDOWN"

    t_cool = time.time()

    start_cool_pct = actual_pct

    while time.time() - t_cool < COOLDOWN_TIME:

        if abort_reason:

            raise RuntimeError(abort_reason)

        prog = (time.time() - t_cool) / COOLDOWN_TIME

        actual_pct = max(0.0, start_cool_pct * (1.0 - prog))

        target_pct = 0.0

        send_throttle_pct(actual_pct)

        safe_spin(1.0 / CMD_HZ)

        maybe_log()



    if abort_reason:
        print(f"ALARM_COOLDOWN ({abort_reason}): 30% -> 0% за 10 сек...", flush=True)
        cd_sec = 10.0
        cd_start = min(30.0, actual_pct)
        t_cd0 = time.monotonic()
        while (time.monotonic() - t_cd0) < cd_sec:
            rem = max(0.0, 1.0 - ((time.monotonic() - t_cd0) / cd_sec))
            actual_pct = cd_start * rem
            cmds = [0] * max(8, ESC_INDEX + 1)
            cmds[ESC_INDEX] = int(round((actual_pct / 100.0) * 8191.0))
            try:
                node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=1))
                node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))
            except Exception:
                pass
            t_now = last_t + (time.monotonic() - t_cd0)
            print(f"LIVE|{t_now:.2f}|0.00|{filtered_thrust:.2f}|{esc_curr:.2f}|{actual_pct:.1f}|{int(esc_rpm)}|{esc_volt:.2f}|{esc_temp:.1f}|0.00", flush=True)
            try:
                writer.writerow([f"{t_now:.2f}", "ALARM_COOLDOWN", "0.0", f"{actual_pct:.1f}", int(esc_rpm), f"{esc_volt:.2f}", f"{esc_curr:.2f}", f"{filtered_thrust:.2f}", "0.0", f"{esc_temp:.1f}", "0.00"])
            except Exception:
                pass
            safe_spin(1.0 / CMD_HZ)
    print("Boevoy test s vintom uspeshno zavershen!")

except KeyboardInterrupt:
    print("\n[!] Ostanovleno polzovatelem (Ctrl+C)!")
except RuntimeError as err:
    print(f"\n[!] AVARIYNAYA OSTANOVKA ({err}): 30% -> 0% за 10 сек...", flush=True)
    cd_start, t_cd0 = min(30.0, actual_pct), time.monotonic()
    while (time.monotonic() - t_cd0) < 10.0:
        actual_pct = cd_start * max(0.0, 1.0 - ((time.monotonic() - t_cd0) / 10.0))
        send_throttle_pct(actual_pct)
        t_now = last_t + (time.monotonic() - t_cd0)
        print(f"LIVE|{t_now:.2f}|0.00|{filtered_thrust:.2f}|{esc_curr:.2f}|{actual_pct:.1f}|{int(esc_rpm)}|{esc_volt:.2f}|{esc_temp:.1f}|0.00", flush=True)
        try: writer.writerow([f"{t_now:.2f}", "ALARM_COOLDOWN", "0.0", f"{actual_pct:.1f}", int(esc_rpm), f"{esc_volt:.2f}", f"{esc_curr:.2f}", f"{filtered_thrust:.2f}", "0.0", f"{esc_temp:.1f}", "0.00"])
        except Exception: pass
        safe_spin(0.1)
finally:
    print("Vyklyuchenie motora i snyatie armirovaniya...")
    for _ in range(30):
        try:
            node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=0))
            node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=list((0,) * (ESC_INDEX + 1))))
        except Exception: pass
        safe_spin(0.02)
    for t in ("/devices/stand_tare/controls/rpm", "/devices/dronecan_18_dronecan/controls/rpm", "/devices/dronecan_18_a3b_v2_5_1_7382/controls/rpm", "/devices/dronecan_18_node_18/controls/rpm"): mq.publish(t, "0")
    mq.loop_stop(); csv_file.close()
    try: node.close()
    except Exception: pass
    print("Gotovo:", file_only)
