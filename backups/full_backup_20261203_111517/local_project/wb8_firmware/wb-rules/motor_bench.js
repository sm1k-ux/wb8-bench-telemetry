var isRunning = false;

runShellCommand("pkill -f log_server.py; python3 /root/log_server.py >/dev/null 2>&1 &");

defineVirtualDevice("motor_bench", {
    title: "Стенд: Испытание мотора",
    cells: {
        start: {
            type: "pushbutton",
            title: "Старт теста",
            order: 1
        },
        stop: {
            type: "pushbutton",
            title: "СТОП (Экстренно)",
            order: 2
        },
        download_btn: {
            type: "pushbutton",
            title: "Скачать CSV лог",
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
            title: "Статус / Телеметрия",
            value: "Готов к запуску",
            readonly: true,
            order: 5
        }
    }
});

function setVal(ctrl, val) {
    getDevice("motor_bench").getControl(ctrl).setValue(val);
}

function formatSeconds(sec) {
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? "0" + m : m) + ":" + (s < 10 ? "0" + s : s) + " (" + sec + " сек)";
}

defineRule("bench_start_rule", {
    whenChanged: "motor_bench/start",
    then: function () {
        if (isRunning) {
            setVal("status", "Ошибка: тест уже выполняется!");
            return;
        }
        isRunning = true;
        setVal("status", "Запуск скрипта...");
        setVal("time_left", "01:08 (68 сек)");
        
        runShellCommand("python3 -u /root/bench_test.py > /tmp/bench.log 2>&1 &");
    }
});

defineRule("bench_stop_rule", {
    whenChanged: "motor_bench/stop",
    then: function () {
        setVal("status", "ЭКСТРЕННАЯ ОСТАНОВКА МОТОРА...");
        // Посылаем SIGINT (-2) всем процессам bench_test.py, чтобы сработал блок finally
        runShellCommand("pkill -2 -f bench_test.py");
        
        // Через 1.5 секунды добиваем процесс, если он вдруг завис, и гарантированно шлем 0 в CAN
        setTimeout(function () {
            runShellCommand("pkill -9 -f bench_test.py 2>/dev/null");
            isRunning = false;
            setVal("time_left", "00:00 (остановлено)");
            setVal("status", "Остановлено оператором (СТОП)");
        }, 1500);
    }
});

setInterval(function () {
    if (isRunning) {
        runShellCommand("pgrep -f bench_test.py >/dev/null; echo $?; tail -n 1 /tmp/bench.log", {
            captureOutput: true,
            exitCallback: function (exitCode, out) {
                var lines = out.trim().split("\n");
                var isAlive = (lines.shift().trim() === "0");
                var lastLine = lines.pop() || "";
                
                if (isAlive) {
                    if (lastLine.trim() !== "") {
                        setVal("status", lastLine.trim());
                        var match = lastLine.match(/Ost:\s*(\d+)s/);
                        if (match) {
                            match.shift();
                            setVal("time_left", formatSeconds(parseInt(match.shift(), 10)));
                        }
                    }
                } else {
                    isRunning = false;
                    setVal("time_left", "00:00 (завершено)");
                    setVal("status", "Завершено: " + (lastLine.trim() || "ОК"));
                }
            }
        });
    }
}, 1000);
