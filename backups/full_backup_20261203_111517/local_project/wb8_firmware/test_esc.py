import time
import dronecan

node = dronecan.make_node('/dev/ttyACM0', node_id=126, bitrate=1000000, baudrate=1000000)
dronecan.load_dsdl()

# Подключаем монитор узлов, чтобы увидеть ID и название регулятора
monitor = dronecan.app.node_monitor.NodeMonitor(node)
dna = dronecan.app.dynamic_node_id.CentralizedServer(node, monitor)

def on_status(event):
    m = event.message
    print(f"[Узел {event.transfer.source_node_id}] ESC {m.esc_index}: {m.rpm} RPM | {m.voltage:.1f} В | {m.current:.1f} А | err={m.error_count}")

node.add_handler(dronecan.uavcan.equipment.esc.Status, on_status)

def safe_spin(duration):
    try:
        node.spin(duration)
    except dronecan.transport.TransferError:
        pass

def broadcast_all_channels(raw_val):
    # Отправляем одинаковое значение сразу в 16 каналов (индексы 0..15)
    cmds = list((raw_val,) * 16)
    node.broadcast(dronecan.uavcan.equipment.esc.RawCommand(cmd=cmds))

try:
    print("Фаза 1: Армирование (подаем 0% газа 3 секунды)...")
    t0 = time.time()
    while time.time() - t0 < 3.0:
        broadcast_all_channels(0)
        safe_spin(0.02)

    # Выводим найденные узлы в шине
    for nid, info in monitor.find_all(lambda _: True):
        name = info.info.name.decode('utf-8', errors='ignore') if info.info else 'Unknown'
        print(f"Найден узел ID={nid}: {name}")

    print("\nФаза 2: Подаем 12% газа (1000) на все каналы на 3 секунды...")
    t0 = time.time()
    while time.time() - t0 < 3.0:
        broadcast_all_channels(1000)
        safe_spin(0.02)

finally:
    print("\nОстановка (0%)...")
    for _ in range(20):
        broadcast_all_channels(0)
        safe_spin(0.02)
    node.close()
