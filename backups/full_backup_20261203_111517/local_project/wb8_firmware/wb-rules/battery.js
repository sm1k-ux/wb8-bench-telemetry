var LIPO_14S_CURVE = [
    {v: 58.80, p: 100}, {v: 58.10, p: 95}, {v: 57.54, p: 90}, {v: 57.12, p: 85},
    {v: 56.28, p: 80},  {v: 55.72, p: 75}, {v: 55.30, p: 70}, {v: 54.74, p: 65},
    {v: 54.18, p: 60},  {v: 53.90, p: 55}, {v: 53.76, p: 50}, {v: 53.48, p: 45},
    {v: 53.20, p: 40},  {v: 53.06, p: 35}, {v: 52.78, p: 30}, {v: 52.50, p: 25},
    {v: 52.22, p: 20},  {v: 51.94, p: 15}, {v: 51.66, p: 10}, {v: 50.54, p: 5},
    {v: 46.20, p: 0}
];

defineVirtualDevice("battery_14s", {
    title: "Батарея 14S Li-Po",
    cells: {
        voltage: { title: "Напряжение, В", type: "voltage", value: 0, order: 1 },
        soc: { title: "Заряд батареи, %", type: "value", units: "%", value: 0, order: 2 },
        current: { title: "Ток датчика, А", type: "value", units: "А", value: 0, order: 3 },
        cell_avg: { title: "Среднее на ячейку, В", type: "voltage", value: 0, order: 4 }
    }
});

function calcLipo14sSoc(v) {
    if (v <= 10.0) return 0;
    if (v >= 58.80) return 100;
    if (v <= 46.20) return 0;
    var prev = null, result = 0;
    LIPO_14S_CURVE.forEach(function(pt) {
        if (prev !== null && v <= prev.v && v >= pt.v) {
            result = Math.round(pt.p + (v - pt.v) / (prev.v - pt.v) * (prev.p - pt.p));
        }
        prev = pt;
    });
    return result;
}

defineRule("bat_sensor_current", {
    whenChanged: "wb-modbus-1-0/Ток",
    then: function(newVal) {
        dev["battery_14s/current"] = Math.round((Number(newVal) || 0) * 100) / 100;
    }
});

defineRule("bat_volt_esc", {
    whenChanged: "+/voltage",
    then: function(newVal, devName) {
        if (devName.indexOf("dronecan") !== -1) {
            var v = Number(newVal) || 0;
            if (v > 10.0) {
                dev["battery_14s/voltage"] = Math.round(v * 100) / 100;
                dev["battery_14s/cell_avg"] = Math.round((v / 14.0) * 100) / 100;
                dev["battery_14s/soc"] = calcLipo14sSoc(v);
            }
        }
    }
});
