import time
import csv
from datetime import datetime
import serial
import dronecan
import paho.mqtt.client as mqtt

# === НАСТРОЙКИ ИСПЫТАНИЙ ПИД (ЦЕЛЕВОЙ ШАГ 40 Н) ===
PORT = "/dev/ttyACM0"
BAUDRATE = 1000000
BITRATE = 1000000
ESC_INDEX = 8
CMD_HZ = 50

ARM_TIME = 2.0                  # Время армирования (0% газа), сек
STEP_DURATION = 30.0            # Длительность шага уставки, сек

# Целевой шаг: 40 Н
TARGET_STEPS = (40.0,)

# Ограничения газа и плавность
GAS_IDLE_PCT = 5.0              # Холостой ход, когда датчик не нажат (5%)
GAS_MAX_PCT = 60.0              # Максимальный допустимый газ (60%)
MAX_SLEW_RATE = 30.56           # Разгон/сброс с 5% до 60% (дельта 55%) за 1.8 сек = 30.56%/сек
HAND_RELEASE_THRUST = 2.0       # Если тяга < 2 Н -> возврат на холостой ход 5%
THRUST_NEG_CUTOFF = -30.0       # Аварийный сброс в 0% при отрицательной тяге <= -30 Н

# Коэффициенты ПИД и фильтр шумов датчика
KP = 0.16                       # Пропорциональный
KI = 0.06                       # Интегральный
KD = 0.00                       # Дифференциальный
FILTER_ALPHA = 0.2              # Сглаживание сигнала тензодатчика

TOPIC_THRUST = "/devices/stand_tare/controls/thrust"
TOPIC_TORQUE = "/devices/stand_tare/controls/torque"

MAX_CURRENT_A = 80.0
MAX_TEMP_C = 85.0
MIN_VOLTAGE_V = 42.0

total_duration = ARM_TIME + len(TARGET_STEPS) * STEP_DURATION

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

# Принудительно закрываем предыдущую SLCAN-сессию в адаптере перед инициализацией DroneCAN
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

node = dronecan.make_node(PORT, node_id=126, bitrate=BITRATE, baudrate=BAUDRATE)
dronecan.load_dsdl()

ts = datetime.now().strftime("%Y%m%d_%H%M%S")
file_only = "pid_debug_" + ts + ".csv"
log_name = "/root/bench_logs/" + file_only
with open("/tmp/last_pid_debug.name", "w") as lf:
    lf.write(file_only)

csv_file = open(log_name, "w", newline="")
writer = csv.writer(csv_file)
writer.writerow((
    "Time_sec", "Step_Idx", "Target_Thrust", "Raw_Thrust", "Filt_Thrust",
    "Error", "P_term", "I_term", "D_term", "Target_Pct", "Actual_Pct",
    "RPM", "Voltage_V", "Current_A", "Temp_C"
))

start_time = time.time()
step_idx = 0
target_thrust = 0.0
target_pct = 0.0
actual_pct = 0.0
err_val = 0.0
p_term = 0.0
i_term = 0.0
d_term = 0.0
last_print = 0.0
abort_reason = None

def on_status(event):
    global last_print, abort_reason
    m = event.message
    if m.esc_index != ESC_INDEX:
        return
    temp_c = round(m.temperature - 273.15, 1) if m.temperature > 0 else 0.0
    volt = round(m.voltage, 2)
    curr = round(m.current, 2)
    elapsed = round(time.time() - start_time, 3)
    rem = max(0, int(round(total_duration - elapsed)))

    writer.writerow((
        elapsed, step_idx, round(target_thrust, 1), round(raw_thrust, 2), round(filtered_thrust, 2),
        round(err_val, 2), round(p_term, 2), round(i_term, 2), round(d_term, 2),
        round(target_pct, 1), round(actual_pct, 1), m.rpm, volt, curr, temp_c
    ))

    if curr > MAX_CURRENT_A:
        abort_reason = f"Overcurrent: {curr} A > {MAX_CURRENT_A} A"
    elif temp_c > MAX_TEMP_C:
        abort_reason = f"Overtemp: {temp_c} C > {MAX_TEMP_C} C"
    elif 0 < volt < MIN_VOLTAGE_V:
        abort_reason = f"Undervoltage: {volt} V < {MIN_VOLTAGE_V} V"

    if time.time() - last_print >= 0.4:
        last_print = time.time()
        print(f"Ost:{rem:3d}s | Shag {step_idx}/{len(TARGET_STEPS)} | Tsel:{target_thrust:4.1f} Fakt:{filtered_thrust:4.1f} | Gaz:{actual_pct:4.1f}% | {m.rpm:5d} RPM")

node.add_handler(dronecan.uavcan.equipment.esc.Status, on_status)

def send_throttle_pct(pct):
    pct = max(0.0, min(100.0, float(pct)))
    raw = int((pct / 100.0) * 8191)
    try:
        node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=255))
        cmds = list((0,) * ESC_INDEX + (raw,))
        node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))
    except Exception:
        pass

def safe_spin(dt):
    try:
        node.spin(dt)
    except Exception:
        time.sleep(dt)

try:
    print("Start ispytaniy PID (Tsel 40 N). Log:", log_name)
    t0 = time.time()
    while time.time() - t0 < ARM_TIME:
        if abort_reason:
            raise RuntimeError(abort_reason)
        send_throttle_pct(0.0)
        safe_spin(1.0 / CMD_HZ)

    integral = 0.0
    prev_error = 0.0
    last_loop_time = time.time()

    for idx, t_goal in enumerate(TARGET_STEPS, 1):
        step_idx = idx
        target_thrust = float(t_goal)
        t_step = time.time()

        while time.time() - t_step < STEP_DURATION:
            if abort_reason:
                raise RuntimeError(abort_reason)

            now = time.time()
            dt = max(now - last_loop_time, 1e-3)
            last_loop_time = now

            if filtered_thrust <= THRUST_NEG_CUTOFF:
                integral = 0.0
                prev_error = 0.0
                err_val = p_term = i_term = d_term = 0.0
                target_pct = 0.0
                actual_pct = 0.0
            elif filtered_thrust < HAND_RELEASE_THRUST:
                integral = 0.0
                prev_error = 0.0
                err_val = target_thrust - filtered_thrust
                p_term = i_term = d_term = 0.0
                target_pct = GAS_IDLE_PCT
            else:
                err_val = target_thrust - filtered_thrust

                integral += err_val * dt
                max_i = (GAS_MAX_PCT - GAS_IDLE_PCT) / KI if KI > 0 else 0.0
                integral = max(-max_i, min(max_i, integral))

                derivative = (err_val - prev_error) / dt
                prev_error = err_val

                p_term = KP * err_val
                i_term = KI * integral
                d_term = KD * derivative

                pid_out = GAS_IDLE_PCT + p_term + i_term + d_term
                target_pct = max(GAS_IDLE_PCT, min(GAS_MAX_PCT, pid_out))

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

    print("Ispytaniya PID zaversheny!")

except KeyboardInterrupt:
    print("\n[!] Ostanovleno polzovatelem (Ctrl+C)!")
except RuntimeError as err:
    print(f"\n[!] AVARIYNAYA OSTANOVKA: {err}")
finally:
    print("Vyklyuchenie motora...")
    for _ in range(30):
        try:
            node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=0))
            cmds = list((0,) * (ESC_INDEX + 1))
            node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))
        except Exception:
            pass
        safe_spin(0.02)
    mq.loop_stop()
    csv_file.close()
    try:
        node.close()
    except Exception:
        pass
    print("Gotovo:", file_only)
