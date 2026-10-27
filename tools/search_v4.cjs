'use strict';
// Offline sampled-world search. Never accepts an actual opponent private team or Battle state.
const fs=require('fs'),path=require('path'),readline=require('readline');
const {Battle,Teams,Dex,TeamValidator}=require('../vendor/pokemon-showdown/dist/sim');
const {extractChannelMessages}=require('../vendor/pokemon-showdown/dist/sim/battle');
const core=require('./showdown_bridge.cjs'),dex=Dex.mod('champions');
const v2=require('./features_v2.cjs')(dex),tactics=require('./tactics_v3.cjs')(dex),v4=require('./features_v4.cjs')(dex);
const FORMAT='gen9championsvgc2026regmc',validator=new TeamValidator(FORMAT);
const id=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
const base=x=>dex.species.get(String(x).split(',')[0]).baseSpecies;
const emit=m=>process.stdout.write(JSON.stringify(m)+'\n');
let corpus,roots=[];
function filtered(b,seat){return extractChannelMessages(b.log.join('\n'),[Number(seat[1])])[Number(seat[1])].filter(l=>!/^\|(t:|player|seed|debug|uhtml|uhtmlchange)\|/.test(l));}
function encode(b,seat,withActions=true){
  const request=structuredClone(b[seat].activeRequest),history=filtered(b,seat),board={preview:[],facts:[]},ctx=tactics.initial();
  if(!request||request.wait)throw Error('No own decision boundary');
  if(!request.forceSwitch)delete request.noCancel;
  request.side.name=seat==='p1'?'Learner1':'Learner2';
  for(const l of history){core.updateBoard(board,l);tactics.update(ctx,l);}
  const choices=withActions?core.enumerate(request,board):[],extra=tactics.encode(request,board,ctx,choices),typed=v4.encode(request,board,ctx,choices);
  return {seat,phase:request.teamPreview?'preview':request.forceSwitch?'switch':'move',turn:board.turn||0,
    choices,observation:[...core.observation(request,history.slice(-128),board),...v2.observation(request,board),...extra.observation,...typed.observation],
    actions:choices.map((c,i)=>[...core.vector(core.actionTokens(c,request),128),...v2.action(c,request,board),...extra.actions[i],...typed.actions[i]]),
    action_classes:extra.action_classes,tactical:extra.tactical,potential:extra.potential,teacher_v4:typed.teacher,evidence:{request}};
}
function initialize(input){
  if(input.opponent_team||input.battle_state||input.actual_team)throw Error('Private root state is forbidden');
  const e=input.evidence,request=e.request,seat=request.side.id,foe=seat==='p1'?'p2':'p1';
  if(request.teamPreview||request.forceSwitch||e.board.turn!==1)throw Error('Search currently supports fresh turn-one move roots only; later states require a verified history reconstructor');
  if((e.history||[]).some(l=>/^\|move\|/.test(l)))throw Error('History already contains executed moves');
  const names=e.board.preview.filter(l=>l.startsWith(foe+'|')).map(l=>base(l.split('|')[1]));
  if(names.length!==6||new Set(names).size!==6)throw Error('Invalid public six');
  const context=tactics.initial();for(const l of e.history)tactics.update(context,l);
  const own=Teams.unpack(input.own_packed);if(validator.validateTeam(own))throw Error('Invalid own known team');
  const poolBySpecies=new Map();
  for(const team of corpus.train){
    for(const set of Teams.unpack(team.packed)){
      const species=base(set.species);if(!poolBySpecies.has(species))poolBySpecies.set(species,[]);
      poolBySpecies.get(species).push(set);
    }
  }
  let randomState=input.seed>>>0;
  const random=()=>{randomState=(Math.imul(randomState,1664525)+1013904223)>>>0;return randomState/2**32;};
  const sample=a=>a[Math.floor(random()*a.length)];
  const samePublic=known=>set=>{
    if(!known)return true;
    return (!known.ability||id(set.ability)===id(known.ability))&&(!known.item||id(set.item)===id(known.item))&&
      (known.moves||[]).every(m=>set.moves.map(id).includes(id(m)));
  };
  const visible=['a','b'].map(slot=>context.slots[foe+slot]);
  if(visible.some(x=>!x))throw Error('Both public opposing leads required');
  const leadNames=visible.map(x=>base(x.details));
  roots=[];
  for(let w=0;w<input.worlds;w++){
    let enemy;
    for(let attempt=0;attempt<64;attempt++){
      enemy=names.map(species=>{
        const seen=Object.values(context.mons).find(m=>m.side===foe&&base(m.details)===species);
        const candidates=(poolBySpecies.get(species)||[]).filter(samePublic(seen));
        if(!candidates.length)throw Error('No legal training-corpus belief set for '+species);
        return structuredClone(sample(candidates));
      });
      if(!validator.validateTeam(enemy))break;
      enemy=null;
    }
    if(!enemy)throw Error('Could not sample a legal joint team without duplicate items');
    const seed=[1,2,3,4].map(()=>Math.floor(random()*65536));
    const options={formatid:FORMAT,seed,strictChoices:true};
    options[seat]={name:seat==='p1'?'Learner1':'Learner2',team:own};
    options[foe]={name:foe==='p1'?'Learner1':'Learner2',team:enemy};
    const battle=new Battle(options);
    const ownOrder=request.side.pokemon.slice(0,4).map(m=>own.findIndex(s=>base(s.species)===base(m.details))+1);
    const leads=leadNames.map(s=>names.indexOf(s)+1),back=names.map((_,i)=>i+1).filter(i=>!leads.includes(i));
    // Reserve selection is hidden and sampled, never copied from the real opponent.
    for(let i=back.length-1;i>0;i--){const j=Math.floor(random()*(i+1));[back[i],back[j]]=[back[j],back[i]];}
    const selections={};selections[seat]='team '+ownOrder.join('');selections[foe]='team '+[...leads,...back.slice(0,2)].join('');
    battle.makeChoices(selections.p1,selections.p2);
    // Own state and observed initial boosts/weather must agree; otherwise fail closed.
    const actual=battle[seat].activeRequest;
    if(actual.side.pokemon.some((m,i)=>m.condition!==request.side.pokemon[i].condition))throw Error('Sampled initialization disagrees with own public state');
    const simulated=tactics.initial();for(const l of filtered(battle,seat))tactics.update(simulated,l);
    if(simulated.weather!==context.weather)throw Error('Sampled initialization disagrees with public weather');
    for(const side of [seat,foe])for(const slot of ['a','b']){
      if(JSON.stringify(simulated.slots[side+slot]?.boosts)!==JSON.stringify(context.slots[side+slot]?.boosts))throw Error('Sampled initial boosts disagree');
    }
    // Showdown's object serializer deliberately shares the log array. Store an
    // immutable JSON string so every counterfactual receives its own full state.
    roots.push({battle:JSON.stringify(battle.toJSON()),seat,foe,world:w});
    battle.destroy();
  }
  return roots.map(r=>({world:r.world,opponent:encode(Battle.fromJSON(r.battle),r.foe)}));
}
function cells(input){
  const root=roots[input.world];if(!root)throw Error('Unknown sampled world');
  if(input.own_actions.length>8||input.foe_actions.length>8||input.seeds.length>16)throw Error('Offline search budget exceeded');
  const output=[];
  for(let row=0;row<input.own_actions.length;row++)for(let col=0;col<input.foe_actions.length;col++)for(const seed of input.seeds){
    const battle=Battle.fromJSON(root.battle);battle.resetRNG(seed);
    const choices={};choices[root.seat]=input.own_actions[row];choices[root.foe]=input.foe_actions[col];
    try{battle.makeChoices(choices.p1,choices.p2);}
    catch(error){throw Error(JSON.stringify({world:input.world,row,col,own:choices[root.seat],foe:choices[root.foe],seed,error:error.message,stack:error.stack}));}
    // Let a sampled opponent resolve its own pivot while our side is waiting.
    for(let n=0;n<6&&!battle.ended&&battle[root.seat].activeRequest?.wait;n++){
      const other=battle[root.foe];other.autoChoose();battle.commitChoices();
    }
    const terminal=battle.ended?(battle.winner===battle[root.seat].name?1:battle.winner?-1:0):null;
    output.push({row,col,terminal,...(terminal===null?{successor:encode(battle,root.seat,false)}:{})});
    battle.destroy();
  }
  return output;
}
function handle(msg){
  if(msg.type==='initialize'){
    if(!Number.isInteger(msg.worlds)||msg.worlds<1||msg.worlds>16)throw Error('World budget must be 1–16');
    corpus=JSON.parse(fs.readFileSync(path.join(__dirname,'../artifacts/stage3/corpus.json')));
    return {type:'worlds',worlds:initialize(msg)};
  }
  if(msg.type==='cells')return {type:'cells',cells:cells(msg)};
  if(msg.type==='quit')process.exit(0);
  throw Error('Unknown offline search message');
}
if(require.main===module){
  readline.createInterface({input:process.stdin}).on('line',line=>{try{emit(handle(JSON.parse(line)));}catch(e){emit({type:'fatal',message:e.message});}});
  emit({type:'ready',format:FORMAT,scope:'fresh-turn-one sampled-world offline search'});
}
module.exports={initialize,cells,encode,handle};
