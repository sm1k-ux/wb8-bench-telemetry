import time
import csv
from datetime import datetime
import dronecan
import paho.mqtt.client as mqtt

# === НАСТРОЙКИ ТЯГОВОГО ТЕСТА ===
PORT = "/dev/ttyACM0"
BAUDRATE = 1000000
BITRATE = 1000000
ESC_INDEX = 8
CMD_HZ = 50

ARM_TIME = 2.0            # Время армирования (0% газа), сек
TEST_DURATION = 30.0      # Длительность активной фазы теста, сек
RAMP_TIME = 1.0           # Базовый интервал времени рампы, сек

THRUST_THRESHOLD = 10.0   # Порог срабатывания по тензодатчику
GAS_LOW_PCT = 5.0         # Постоянный газ при тяге <= +10.0 (%)
GAS_MAX_PCT = 60.0        # Максимальное ограничение газа (%)

# Скорость изменения газа: 10% за 1.0 сек = 10%/сек
MAX_SLEW_RATE = 10.0 / RAMP_TIME if RAMP_TIME > 0 else 1000.0

TOPIC_THRUST = "/devices/stand_tare/controls/thrust"
TOPIC_TORQUE = "/devices/stand_tare/controls/torque"

MAX_CURRENT_A = 80.0
MAX_TEMP_C = 85.0
MIN_VOLTAGE_V = 42.0

total_duration = ARM_TIME + TEST_DURATION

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
file_only = "thrust_test_" + ts + ".csv"
log_name = "/root/bench_logs/" + file_only
with open("/tmp/last_thrust_log.name", "w") as lf:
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
        mode_tag = "PROP" if thrust_val > THRUST_THRESHOLD else "BASE"
        print(f"Ost: {rem:3d}s | {phase:4s} [{mode_tag}] | Gaz: {actual_pct:4.1f}%->{target_pct:4.1f}% | {m.rpm:5d} RPM | Thrust: {thrust_val:.2f}")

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
    print("Start tyagovogo testa. Log:", log_name)
    phase = "ARM"
    target_pct = 0.0
    actual_pct = 0.0
    t0 = time.time()
    while time.time() - t0 < ARM_TIME:
        if abort_reason:
            raise RuntimeError(abort_reason)
        send_throttle_pct(0.0)
        safe_spin(1.0 / CMD_HZ)

    phase = "TEST"
    t_test = time.time()
    last_step_time = time.time()
    while time.time() - t_test < TEST_DURATION:
        if abort_reason:
            raise RuntimeError(abort_reason)
        
        now = time.time()
        dt = now - last_step_time
        last_step_time = now

        # Определяем целевой газ: <= 10.0 -> 5%, > 10.0 -> равно значению тяги, но не выше 60%
        if thrust_val <= THRUST_THRESHOLD:
            target_pct = GAS_LOW_PCT
        else:
            target_pct = min(float(thrust_val), GAS_MAX_PCT)

        # Плавная рампа (приращение или убавление со скоростью MAX_SLEW_RATE %/сек)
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

    print("Tyagovyy test uspeshno zavershen!")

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
