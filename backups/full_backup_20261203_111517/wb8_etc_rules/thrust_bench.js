var isThrustRunning = false;

defineVirtualDevice("thrust_bench", {
    title: "Стенд: Тяговый тест",
    cells: {
        start: {
            type: "pushbutton",
            title: "Старт тягового теста",
            order: 1
        },
        stop: {
            type: "pushbutton",
            title: "СТОП (Тяговый тест)",
            order: 2
        },
        download_btn: {
            type: "pushbutton",
            title: "Скачать лог (Тяговый тест)",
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

function setThrustVal(ctrl, val) {
    getDevice("thrust_bench").getControl(ctrl).setValue(val);
}

function formatThrustSec(sec) {
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? "0" + m : m) + ":" + (s < 10 ? "0" + s : s) + " (" + sec + " сек)";
}

defineRule("thrust_start_rule", {
    whenChanged: "thrust_bench/start",
    then: function () {
        if (isThrustRunning) {
            setThrustVal("status", "Ошибка: тяговый тест уже выполняется!");
            return;
        }
        isThrustRunning = true;
        setThrustVal("status", "Запуск тягового теста...");
        setThrustVal("time_left", "Расчет...");
        
        runShellCommand("python3 -u /root/thrust_test.py > /tmp/thrust_bench.log 2>&1 &");
    }
});

defineRule("thrust_stop_rule", {
    whenChanged: "thrust_bench/stop",
    then: function () {
        setThrustVal("status", "ЭКСТРЕННАЯ ОСТАНОВКА МОТОРА...");
        runShellCommand("pkill -2 -f thrust_test.py");
        
        setTimeout(function () {
            runShellCommand("pkill -9 -f thrust_test.py 2>/dev/null");
            isThrustRunning = false;
            setThrustVal("time_left", "00:00 (остановлено)");
            setThrustVal("status", "Остановлено оператором (СТОП)");
        }, 1500);
    }
});

setInterval(function () {
    if (isThrustRunning) {
        runShellCommand("pgrep -f thrust_test.py >/dev/null; echo $?; tail -n 1 /tmp/thrust_bench.log", {
            captureOutput: true,
            exitCallback: function (exitCode, out) {
                var lines = out.trim().split("\n");
                var isAlive = (lines.shift().trim() === "0");
                var lastLine = lines.pop() || "";
                
                if (isAlive) {
                    if (lastLine.trim() !== "") {
                        setThrustVal("status", lastLine.trim());
                        var match = lastLine.match(/Ost:\s*(\d+)s/);
                        if (match) {
                            setThrustVal("time_left", formatThrustSec(parseInt(match[1], 10)));
                        }
                    }
                } else {
                    isThrustRunning = false;
                    setThrustVal("time_left", "00:00 (завершено)");
                    setThrustVal("status", "Завершено: " + (lastLine.trim() || "ОК"));
                }
            }
        });
    }
}, 1000);
