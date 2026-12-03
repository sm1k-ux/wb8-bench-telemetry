var THRUST_TOPIC = "wb-mai6_11_2/IN 5 Value";
var TORQUE_TOPIC = "wb-mai6_11_2/IN 6 Value";
var THROTTLE_TOPIC = "ITEM1/slider";
var thrustTare = 0, torqueTare = 0, isTesting = false;
var thrustHistory = [], torqueHistory = [];

defineVirtualDevice("stand_tare", {
    title: "Стенд (авто-ноль)",
    cells: {
        thrust: { title: "Тяга (тара), Н", type: "value", value: 0, order: 1 },
        torque: { title: "Момент (тара), Н*м", type: "value", value: 0, order: 2 },
        rpm: { title: "Обороты, об/мин", type: "value", value: 0, order: 3 },
        reverse_mode: { title: "Реверс тяги (Вкл/Выкл)", type: "switch", value: false, order: 4 },
        reset_btn: { title: "Обнулить вручную", type: "pushbutton", order: 5 },
        tare_seq: { title: "Триггер тары", type: "value", value: 0, order: 6 }
    }
});

function updateTaredThrust() {
    var raw = Number(dev[THRUST_TOPIC]) || 0;
    var val = Math.round((raw - thrustTare) * 100) / 100;
    if (dev["stand_tare/reverse_mode"]) val = (val === 0) ? 0 : -val;
    dev["stand_tare/thrust"] = val;
}

setInterval(function() {
    if ((Number(dev[THROTTLE_TOPIC]) || 0) === 0 && !isTesting) {
        thrustHistory.push(Number(dev[THRUST_TOPIC]) || 0);
        torqueHistory.push(Number(dev[TORQUE_TOPIC]) || 0);
        if (thrustHistory.length > 10) thrustHistory.shift();
        if (torqueHistory.length > 10) torqueHistory.shift();
    }
}, 200);

defineRule("auto_tare_on_start", { whenChanged: THROTTLE_TOPIC, then: function(v) {
    if ((Number(v) || 0) > 0 && !isTesting) {
        if (thrustHistory.length >= 4) {
            var sliceTh = thrustHistory.slice(0, -2), sliceTo = torqueHistory.slice(0, -2);
            var sTh = 0, sTo = 0;
            sliceTh.forEach(function(x) { sTh += x; });
            sliceTo.forEach(function(x) { sTo += x; });
            thrustTare = sTh / sliceTh.length; torqueTare = sTo / sliceTo.length;
        } else { thrustTare = Number(dev[THRUST_TOPIC]) || 0; torqueTare = Number(dev[TORQUE_TOPIC]) || 0; }
        isTesting = true;
    } else if ((Number(v) || 0) === 0) isTesting = false;
}});

defineRule("manual_tare_reset", { whenChanged: "stand_tare/reset_btn", then: function() {
    thrustTare = Number(dev[THRUST_TOPIC]) || 0; torqueTare = Number(dev[TORQUE_TOPIC]) || 0;
    dev["stand_tare/thrust"] = 0; dev["stand_tare/torque"] = 0;
}});

defineRule("remote_tare_seq", { whenChanged: "stand_tare/tare_seq", then: function() {
    thrustTare = Number(dev[THRUST_TOPIC]) || 0; torqueTare = Number(dev[TORQUE_TOPIC]) || 0;
    dev["stand_tare/thrust"] = 0; dev["stand_tare/torque"] = 0;
}});

defineRule("switch_reverse_thrust", { whenChanged: "stand_tare/reverse_mode", then: function(newValue) {
    dev["stand_tare/reverse_mode"] = Boolean(newValue);
    updateTaredThrust();
}});

defineRule("calc_tared_thrust", { whenChanged: THRUST_TOPIC, then: function() { updateTaredThrust(); } });
defineRule("calc_tared_torque", { whenChanged: TORQUE_TOPIC, then: function(v) { dev["stand_tare/torque"] = Math.round((Number(v) - torqueTare) * 100) / 100; }});
