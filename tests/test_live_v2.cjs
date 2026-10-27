'use strict';
const assert=require('assert/strict'),fs=require('fs'),path=require('path');
const {normalizeRequest,encodeSnapshot}=require('../tools/live_bridge.cjs');
const fixtures=JSON.parse(fs.readFileSync(path.join(__dirname,'../research/live-v2-fixtures.json'),'utf8'));
for(const [phase,msg] of Object.entries(fixtures)){
  const raw=structuredClone(msg.evidence.request);
  raw.rqid=17;raw.noCancel=true;raw.side.name='PublicAccountName';
  const request=normalizeRequest(raw,msg.seat);
  const result=encodeSnapshot(request,msg.evidence.history,msg.evidence.board,true);
  assert.deepEqual(result.observation,msg.observation,phase+' observation parity');
  assert.deepEqual(result.actions,msg.actions,phase+' candidate-feature parity');
  assert.deepEqual(result.choices,msg.choices,phase+' order parity');
  assert.equal(result.observation.length,832);
  assert(result.actions.every(a=>a.length===256&&a.every(Number.isFinite)));
}
console.log('Passed: stage-two live/local encoder parity at preview, move and forced switch; finite structured features.');
