/* Local-only synthetic sample set. No network requests. */
(function (root) {
  "use strict";
  const wave = (t, scale, offset) => Math.sin(t / scale + offset);
  function data(minutes = 60, now = Date.now()) {
    const end = Math.floor(now / 60000) * 60000;
    const points = Array.from({length: minutes + 1}, (_, i) => {
      const t = Math.floor(end / 60000) - minutes + i;
      const spike = Math.max(0, wave(t, 16, 2)) ** 11;
      return {timestamp:new Date(t * 60000).toISOString(),
        cpu_percent: Math.round((23 + 13*wave(t,12,0) + 6*wave(t,2.8,1) + 32*spike)*10)/10,
        memory_percent: Math.round((48 + 3*wave(t,95,1) + 2*wave(t,24,0))*10)/10,
        disk_percent: Math.round((66.2 + .4*wave(t,380,0))*10)/10,
        rx_bytes_per_sec: 120000 + Math.round(44000*wave(t,8,1)),
        tx_bytes_per_sec: 36000 + Math.round(14000*wave(t,10,2))};
    });
    const latest = points[points.length - 1];
    const snapshot = {...latest, uptime_seconds:443501, agent_rss_bytes:25165824,
      memory_total_bytes:8589934592, memory_used_bytes:Math.round(8589934592*latest.memory_percent/100),
      disk_total_bytes:107374182400, disk_used_bytes:Math.round(107374182400*latest.disk_percent/100),
      checks:[{name:"サンプル API",status:"online",latency_ms:6.2},
        {name:"サンプル DB",status:"online",latency_ms:4.8},
        {name:"サンプル Web",status:"online",latency_ms:12.4}],
      processes:[{name:"サンプル API",rss_bytes:159383552},
        {name:"サンプル Worker",rss_bytes:81788928},
        {name:"サンプル DB",rss_bytes:290455552}], status:"normal", alerts:[]};
    return {schema:1,mode:"fixture",interval_seconds:60,capacity:1441,
      thresholds:{warning:80,critical:95},stale:false,snapshot,history:points};
  }
  if (typeof module === "object" && module.exports) module.exports = {data};
  else root.PulseDemo = {data};
})(typeof globalThis !== "undefined" ? globalThis : this);
