var isPropTestRunning = false;

defineVirtualDevice("prop_bench", {
    title: "Стенд: Боевой тест с винтом (20 Н)",
    cells: {
        start: { type: "pushbutton", title: "Старт теста (с винтом)", order: 1 },
        stop: { type: "pushbutton", title: "СТОП (Экстренно - Винт)", order: 2 },
        download_btn: { type: "pushbutton", title: "Скачать лог (Боевой тест)", order: 3 },
        time_left: { type: "text", title: "Осталось до конца", value: "00:00 (ожидание)", readonly: true, order: 4 },
        status: { type: "text", title: "Текущий шаг / Телеметрия", value: "Готов к запуску (С ВИНТОМ)", readonly: true, order: 5 }
    }
});

function setPropVal(ctrl, val) {
    getDevice("prop_bench").getControl(ctrl).setValue(val);
}

function formatPropSec(sec) {
    if (isNaN(sec) || sec < 0) sec = 0;
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? "0" + m : m) + ":" + (s < 10 ? "0" + s : s) + " (" + sec + " сек)";
}

defineRule("prop_test_start_rule", {
    whenChanged: "prop_bench/start",
    then: function () {
        if (isPropTestRunning) {
            setPropVal("status", "Ошибка: боевой тест уже выполняется!");
            return;
        }
        isPropTestRunning = true;
        setPropVal("status", "Запуск боевого теста...");
        setPropVal("time_left", "00:30 (30 сек)");
        runShellCommand("/root/run_prop_test.sh > /tmp/prop_test.log 2>&1 &");
    }
});
defineRule("prop_test_stop_rule", {
    whenChanged: "prop_bench/stop",
    then: function () {
        setPropVal("status", "ЭКСТРЕННАЯ ОСТАНОВКА ВИНТА...");
        runShellCommand("pkill -2 -f '[p]rop_test.py'");
        setTimeout(function () {
            runShellCommand("pkill -9 -f '[p]rop_test.py'");
            isPropTestRunning = false;
            setPropVal("time_left", "00:00 (остановлено)");
            setPropVal("status", "Остановлено оператором (СТОП)");
        }, 1500);
    }
});

setInterval(function () {
    if (isPropTestRunning) {
        runShellCommand("pgrep -f '[r]un_prop_test.sh|[p]rop_test.py' >/dev/null; echo $?; tail -n 1 /tmp/prop_test.log", {
            captureOutput: true,
            exitCallback: function (exitCode, out) {
                var lines = out.trim().split("\n");
                var isAlive = (lines.shift().trim() === "0");
                var lastLine = lines.pop() || "";
                if (isAlive) {
                    if (lastLine.trim() !== "") {
                        setPropVal("status", lastLine.trim());
                        var match = lastLine.match(/Ost:\s*(\d+)s/);
                        if (match) {
                            var secLeft = parseInt(match.pop(), 10);
                            setPropVal("time_left", formatPropSec(secLeft));
                        }
                    }
                } else {
                    isPropTestRunning = false;
                    setPropVal("time_left", "00:00 (завершено)");
                    setPropVal("status", "Завершено: " + (lastLine.trim() || "ОК"));
                }
            }
        });
    }
}, 500);
