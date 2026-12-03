var isPidDebugRunning = false;

defineVirtualDevice("pid_debug_bench", {
    title: "Стенд: Отладка ПИД (без винта)",
    cells: {
        start: {
            type: "pushbutton",
            title: "Старт отладки ПИД",
            order: 1
        },
        stop: {
            type: "pushbutton",
            title: "СТОП (Отладка ПИД)",
            order: 2
        },
        download_btn: {
            type: "pushbutton",
            title: "Скачать лог (Отладка ПИД)",
            order: 3
        },
        time_left: {
            type: "text",
            title: "Осталось до конца",
            value: "00:00 (ожидание)",
            readonly: true,
            order: 4
        },
        status: {
            type: "text",
            title: "Текущий шаг / Телеметрия",
            value: "Готов к запуску (без винта)",
            readonly: true,
            order: 5
        }
    }
});

function setPidVal(ctrl, val) {
    getDevice("pid_debug_bench").getControl(ctrl).setValue(val);
}

function formatPidSec(sec) {
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? "0" + m : m) + ":" + (s < 10 ? "0" + s : s) + " (" + sec + " сек)";
}

defineRule("pid_debug_start_rule", {
    whenChanged: "pid_debug_bench/start",
    then: function () {
        if (isPidDebugRunning) {
            setPidVal("status", "Ошибка: отладка ПИД уже запущена!");
            return;
        }
        isPidDebugRunning = true;
        setPidVal("status", "Очистка порта и запуск...");
        setPidVal("time_left", "03:02 (182 сек)");
        
        runShellCommand("pkill -9 -f 'bench_test.py|thrust_test.py|pid_debug.py' 2>/dev/null; fuser -k -9 /dev/ttyACM0 2>/dev/null; sleep 0.5; python3 -u /root/pid_debug.py > /tmp/pid_debug.log 2>&1 &");
    }
});

defineRule("pid_debug_stop_rule", {
    whenChanged: "pid_debug_bench/stop",
    then: function () {
        setPidVal("status", "ЭКСТРЕННАЯ ОСТАНОВКА МОТОРА...");
        runShellCommand("pkill -2 -f pid_debug.py");
        
        setTimeout(function () {
            runShellCommand("pkill -9 -f pid_debug.py 2>/dev/null; fuser -k -9 /dev/ttyACM0 2>/dev/null");
            isPidDebugRunning = false;
            setPidVal("time_left", "00:00 (остановлено)");
            setPidVal("status", "Остановлено оператором (СТОП)");
        }, 1500);
    }
});

setInterval(function () {
    if (isPidDebugRunning) {
        runShellCommand("pgrep -f pid_debug.py >/dev/null; echo $?; tail -n 1 /tmp/pid_debug.log", {
            captureOutput: true,
            exitCallback: function (exitCode, out) {
                var lines = out.trim().split("\n");
                var isAlive = (lines.shift().trim() === "0");
                var lastLine = lines.pop() || "";
                
                if (isAlive) {
                    if (lastLine.trim() !== "") {
                        setPidVal("status", lastLine.trim());
                        var match = lastLine.match(/Ost:\s*(\d+)s/);
                        if (match) {
                            setPidVal("time_left", formatPidSec(parseInt(match[1], 10)));
                        }
                    }
                } else {
                    isPidDebugRunning = false;
                    setPidVal("time_left", "00:00 (завершено)");
                    setPidVal("status", "Завершено: " + (lastLine.trim() || "ОК"));
                }
            }
        });
    }
}, 500);
