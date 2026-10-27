'use strict';
const fs=require('fs'),assert=require('assert/strict');
const {Dex}=require('../vendor/pokemon-showdown/dist/sim'),dex=Dex.mod('champions');
const f=require('../tools/features_v4.cjs')(dex),t=require('../tools/tactics_v3.cjs')(dex);
const fixtures=JSON.parse(fs.readFileSync(require('path').join(__dirname,'../research/stage4-fixtures.json')));
for(const [phase,m] of Object.entries(fixtures)){
  assert.equal(m.observation.length,3073);assert(m.actions.every(a=>a.length===468));
  const e=m.evidence,ctx=t.initial();for(const line of e.history)t.update(ctx,line);
  const original=f.encode(e.request,e.board,ctx,m.choices);
  const polluted=structuredClone(e.board);polluted.hiddenOpponentSet={moves:['earthquake'],item:'Choice Band',evs:{atk:32}};
  assert.deepEqual(original,f.encode(e.request,polluted,ctx,m.choices),'Private opponent fields must be ignored');
  assert.equal(original.observation.length,1921);assert(original.observation.every(Number.isFinite));
  if(phase==='preview'){
    const board=structuredClone(e.board),own=e.request.side.id,foe=own==='p1'?'p2':'p1';
    board.preview=board.preview.map((line,i)=>line.startsWith(foe+'|')?foe+'|Archaludon, L50|':line);
    assert.notDeepEqual(f.encode(e.request,board,ctx,m.choices).observation,original.observation);
    assert(new Set(original.teacher.map(x=>x.score.toFixed(6))).size>1,'Preview labels are not random/equal');
  }
}
console.log('Passed stage-four dimensions, typed public-six sensitivity, finite guide labels and hidden-information invariance.');
