var DEVICE_COUNT = 10;
var motorValues = [];
var TOOL = "ITEM";
var MIN_VALUE = 0;
var MAX_VALUE = 100;
var isUpdatingThrottle = false;
var currentThrottle = 0;

for (var i = 0; i < DEVICE_COUNT; i++) { motorValues.push(0); }
runShellCommand("systemctl stop dronecan-bridge.service &");

function setMainThrottle(val) {
    if (isUpdatingThrottle) return;
    isUpdatingThrottle = true;
    try {
        var numValue = Math.round(Number(val)) || 0;
        if (numValue < MIN_VALUE) numValue = MIN_VALUE;
        if (numValue > MAX_VALUE) numValue = MAX_VALUE;
        currentThrottle = numValue;
        motorValues.splice(1, 1, numValue);
        motorValues.splice(8, 1, numValue);
        if (Number(dev["ITEM1/slider"]) !== numValue) dev["ITEM1/slider"] = numValue;
        if (Number(dev["ITEM1/input"]) !== numValue) dev["ITEM1/input"] = numValue;
        if (Number(dev["ITEM8/input"]) !== numValue) dev["ITEM8/input"] = numValue;
        if (dev["ITEM1/active"]) publish("/dronecan/commands/in", JSON.stringify({ cmd: motorValues.slice() }));
    } finally { isUpdatingThrottle = false; }
}
for (var i = 0; i < DEVICE_COUNT; i++) {
    var deviceName = TOOL + i;
    var deviceTitle = (i === 1) ? "Ручное управление мотором" : deviceName;
    var deviceCells = { input: { type: "number", title: "Газ (%)", value: 0, min: MIN_VALUE, max: MAX_VALUE, order: 3, readonly: false } };
    if (i === 1) {
        deviceCells.active = { type: "switch", title: "Активация (Вкл/Выкл)", value: false, order: 1 };
        deviceCells.slider = { type: "range", title: "Слайдер газа (%)", value: 0, min: MIN_VALUE, max: MAX_VALUE, order: 2 };
        deviceCells.step_up = { type: "pushbutton", title: "+10% газа", order: 4 };
        deviceCells.step_down = { type: "pushbutton", title: "-10% газа", order: 7 };
        deviceCells.step_up_5 = { type: "pushbutton", title: "+5% газа", order: 5 };
        deviceCells.step_down_5 = { type: "pushbutton", title: "-5% газа", order: 8 };
        deviceCells.step_up_1 = { type: "pushbutton", title: "+1% газа", order: 6 };
        deviceCells.step_down_1 = { type: "pushbutton", title: "-1% газа", order: 9 };
    }
    defineVirtualDevice(deviceName, { title: deviceTitle, cells: deviceCells, dashboard: { showTitle: true, showCells: true, expanded: true } });

    (function(idx, name) {
        if (idx === 1) {
            defineRule("item1_active_rule", { whenChanged: "ITEM1/active", then: function(newValue) {
                if (newValue) { runShellCommand("systemctl start dronecan-bridge.service &"); }
                else {
                    setMainThrottle(0);
                    for (var k = 0; k < DEVICE_COUNT; k++) { motorValues.splice(k, 1, 0); if (Number(dev[TOOL + k + "/input"]) !== 0) dev[TOOL + k + "/input"] = 0; }
                    publish("/dronecan/commands/in", JSON.stringify({ cmd: motorValues.slice() }));
                    setTimeout(function() { runShellCommand("pkill -2 -f '[p]rop_test.py|[p]id_debug.py|[t]hrust_test.py|[b]ench_test.py'; systemctl stop dronecan-bridge.service &"); }, 200);
                }
            }});
            defineRule("item1_slider_rule", { whenChanged: "ITEM1/slider", then: function(v) { setMainThrottle(v); } });
            defineRule("item1_step_up_rule", { whenChanged: "ITEM1/step_up", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle + 10); } });
            defineRule("item1_step_down_rule", { whenChanged: "ITEM1/step_down", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle - 10); } });
            defineRule("item1_step_up_5_rule", { whenChanged: "ITEM1/step_up_5", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle + 5); } });
            defineRule("item1_step_down_5_rule", { whenChanged: "ITEM1/step_down_5", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle - 5); } });
            defineRule("item1_step_up_1_rule", { whenChanged: "ITEM1/step_up_1", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle + 1); } });
            defineRule("item1_step_down_1_rule", { whenChanged: "ITEM1/step_down_1", then: function() { if (dev["ITEM1/active"]) setMainThrottle(currentThrottle - 1); } });
        }
        defineRule(name + "_input_rule", { whenChanged: name + "/input", then: function(v) {
            var numValue = Number(v) || 0;
            if (idx === 1) { setMainThrottle(numValue); }
            else { if (numValue < MIN_VALUE) numValue = MIN_VALUE; if (numValue > MAX_VALUE) numValue = MAX_VALUE; motorValues.splice(idx, 1, numValue); }
        }});
    })(i, deviceName);
}

setInterval(function() { if (dev["ITEM1/active"]) publish("/dronecan/commands/in", JSON.stringify({ cmd: motorValues.slice() })); }, 100);
