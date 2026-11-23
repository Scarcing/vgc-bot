'use strict';
const assert=require('node:assert/strict');
const {Dex}=require('../vendor/pokemon-showdown/dist/sim');
const dex=Dex.mod('champions'),ots=require('../tools/ots_v6.cjs')(dex);
const a={species:'Garchomp',ability:'Rough Skin',item:'Choice Scarf',moves:['Earthquake','Protect'],
  evs:{spe:32},ivs:{spe:31},nature:'Jolly',stats:{spe:169},selected:true};
const b={...a,evs:{spe:0},nature:'Brave',stats:{spe:90},selected:false};
assert.deepEqual(ots.sheet([a]),ots.sheet([b]));
assert.deepEqual(Object.keys(ots.sheet([a])[0]).sort(),['ability','gender','item','level','moves','species']);
const board={preview:['p2|Garchomp, L50']},request={side:{id:'p1'}};
const flat=x=>[JSON.stringify(x)],vector=(x,n)=>Array.from({length:n},(_,i)=>i===0?JSON.stringify(x).length:0);
const match={game:2,score:{p1:1,p2:0},history:[{winner:'p1',views:{p1:{seen:['Earthquake'],actions:['team 1234']},p2:{actions:['team 5634']}}}]};
const first=ots.extras(request,board,ots.sheet([a]),match,vector,flat);
match.history[0].views.p2.actions=['PRIVATE_SELECTION_MUST_NOT_CHANGE_OPPONENT_INPUT'];
assert.deepEqual(first,ots.extras(request,board,ots.sheet([a]),match,vector,flat));
match.history[0].views.p1.actions=['PUBLIC_PLAYER_OWN_ACTION_CHANGED'];
assert.notDeepEqual(first,ots.extras(request,board,ots.sheet([a]),match,vector,flat));
console.log('OTS whitelist and per-player match-history privacy passed');
