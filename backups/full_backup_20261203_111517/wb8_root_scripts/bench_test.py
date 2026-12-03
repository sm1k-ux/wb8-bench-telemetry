import time
import csv
from datetime import datetime
import dronecan
import paho.mqtt.client as mqtt

# === НАСТРОЙКИ СТЕНДА ===
PORT = "/dev/ttyACM0"
BAUDRATE = 1000000
BITRATE = 1000000
ESC_INDEX = 8
CMD_HZ = 50

ARM_TIME = 2.0
RAMP_TIME = 1.0
HOLD_TIME = 5.0
STEPS_PCT = (5, 10, 15, 20, 25, 30, 25, 20, 15, 10, 5)

TOPIC_THRUST = "/devices/stand_tare/controls/thrust"
TOPIC_TORQUE = "/devices/stand_tare/controls/torque"

MAX_CURRENT_A = 80.0
MAX_TEMP_C = 85.0
MIN_VOLTAGE_V = 42.0

total_duration = ARM_TIME + len(STEPS_PCT) * (RAMP_TIME + HOLD_TIME)

thrust_val = 0.0
torque_val = 0.0

def on_mqtt_msg(client, userdata, msg):
    global thrust_val, torque_val
    try:
        v = float(msg.payload.decode())
        if msg.topic == TOPIC_THRUST:
            thrust_val = v
        elif msg.topic == TOPIC_TORQUE:
            torque_val = v
    except ValueError:
        pass

mq = mqtt.Client()
mq.on_message = on_mqtt_msg
mq.connect("localhost", 1883, 60)
mq.subscribe([(TOPIC_THRUST, 0), (TOPIC_TORQUE, 0)])
mq.loop_start()

node = dronecan.make_node(PORT, node_id=126, bitrate=BITRATE, baudrate=BAUDRATE)
dronecan.load_dsdl()

ts = datetime.now().strftime("%Y%m%d_%H%M%S")
file_only = "test_" + ts + ".csv"
log_name = "/root/bench_logs/" + file_only
with open("/tmp/last_bench_log.name", "w") as lf:
    lf.write(file_only)

csv_file = open(log_name, "w", newline="")
writer = csv.writer(csv_file)
writer.writerow(("Time_sec", "Phase", "Target_Pct", "Actual_Pct", "RPM", "Voltage_V", "Current_A", "Temp_C", "Thrust", "Torque"))

start_time = time.time()
phase = "INIT"
target_pct = 0.0
actual_pct = 0.0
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

    writer.writerow((elapsed, phase, round(target_pct, 1), round(actual_pct, 1), m.rpm, volt, curr, temp_c, thrust_val, torque_val))

    if curr > MAX_CURRENT_A:
        abort_reason = f"Overcurrent: {curr} A > {MAX_CURRENT_A} A"
    elif temp_c > MAX_TEMP_C:
        abort_reason = f"Overtemp: {temp_c} C > {MAX_TEMP_C} C"
    elif 0 < volt < MIN_VOLTAGE_V:
        abort_reason = f"Undervoltage: {volt} V < {MIN_VOLTAGE_V} V"

    if time.time() - last_print >= 0.5:
        last_print = time.time()
        print(f"Ost: {rem:3d}s | {phase:4s} | Gaz: {actual_pct:4.1f}% | {m.rpm:5d} RPM | {curr:4.1f} A | Thrust: {thrust_val} | Torque: {torque_val}")

node.add_handler(dronecan.uavcan.equipment.esc.Status, on_status)

def send_throttle_pct(pct):
    pct = max(0.0, min(100.0, float(pct)))
    raw = int((pct / 100.0) * 8191)
    node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=255))
    cmds = list((0,) * ESC_INDEX + (raw,))
    node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))

def safe_spin(dt):
    try:
        node.spin(dt)
    except dronecan.transport.TransferError:
        pass

try:
    print("Start testa. Log:", log_name)
    phase = "ARM"
    target_pct = 0.0
    actual_pct = 0.0
    t0 = time.time()
    while time.time() - t0 < ARM_TIME:
        if abort_reason:
            raise RuntimeError(abort_reason)
        send_throttle_pct(0.0)
        safe_spin(1.0 / CMD_HZ)

    for idx, step_pct in enumerate(STEPS_PCT, 1):
        target_pct = float(step_pct)
        start_pct = actual_pct
        
        phase = "RAMP"
        t_ramp = time.time()
        while time.time() - t_ramp < RAMP_TIME:
            if abort_reason:
                raise RuntimeError(abort_reason)
            progress = (time.time() - t_ramp) / RAMP_TIME
            actual_pct = start_pct + (target_pct - start_pct) * progress
            send_throttle_pct(actual_pct)
            safe_spin(1.0 / CMD_HZ)

        phase = "HOLD"
        actual_pct = target_pct
        t_hold = time.time()
        while time.time() - t_hold < HOLD_TIME:
            if abort_reason:
                raise RuntimeError(abort_reason)
            send_throttle_pct(actual_pct)
            safe_spin(1.0 / CMD_HZ)

    print("Test uspeshno zavershen!")

except KeyboardInterrupt:
    print("\n[!] Ostanovleno polzovatelem (Ctrl+C)!")
except RuntimeError as err:
    print(f"\n[!] AVARIYNAYA OSTANOVKA: {err}")
finally:
    print("Vyklyuchenie motora...")
    for _ in range(30):
        node.broadcast(dronecan.uavcan.equipment.safety.ArmingStatus(status=0))
        cmds = list((0,) * (ESC_INDEX + 1))
        node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))
        safe_spin(0.02)
    mq.loop_stop()
    csv_file.close()
    node.close()
    print("Gotovo:", file_only)
