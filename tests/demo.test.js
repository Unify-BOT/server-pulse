"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),{data}=require("../demo.js");
test("synthetic demo deterministic and bounded by selected period",()=>{
  const t=1770000000000;
  for(const period of [15,60,360,1440]){
    const d=data(period,t);
    assert.equal(d.mode,"fixture");
    assert.equal(d.history.length,period+1);
    assert.equal(d.schema,1);
    assert.deepEqual(d,data(period,t));
    assert.equal(d.snapshot.timestamp,d.history.at(-1).timestamp);
    for(const p of d.history)for(const key of ["cpu_percent","memory_percent","disk_percent"])assert.ok(p[key]>=0&&p[key]<=100);
  }
});
test("demo snapshot contains only fictional labels",()=>{
  const d=data(15,1770000000000);
  for(const p of [...d.snapshot.processes,...d.snapshot.checks])assert.ok(p.name.startsWith("サンプル"));
  assert.equal(d.stale,false);
});
