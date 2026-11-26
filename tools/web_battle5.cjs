'use strict';
const http=require('node:http'),fs=require('node:fs'),{randomInt,randomUUID}=require('node:crypto');
const {spawn,execFile}=require('node:child_process'),readline=require('node:readline');
const {BattleStream,getPlayerStreams,Teams,TeamValidator,Dex}=require('../vendor/pokemon-showdown/dist/sim');
const features=require('./live_stage5_features.cjs');
const otsFeatures=require('./live_ots_stage5_features.cjs');
const otsSheet=require('./ots_v6.cjs')(Dex.mod('champions')).sheet;
const publicSheet=packed=>Teams.unpack(packed).map(m=>({species:m.species,name:m.name||m.species,moves:m.moves.map(id=>Dex.moves.get(id).name),ability:Dex.abilities.get(m.ability).name,item:Dex.items.get(m.item).name,nature:m.nature||'Serious'}));
const {normalizeRequest,FORMAT}=require('./serve_stage5.cjs');
const {enumerate,updateBoard}=require('./stage5_bridge.cjs');
const dex=Dex.mod('champions'),text=dex.loadTextData();
const MAX_ACTIVE_BATTLES=4,MAX_QUEUED_BATTLES=4;
function moveInfo(id){const m=dex.moves.get(id);return {id:m.id,name:m.name,type:m.type,category:m.category,power:m.basePower,accuracy:m.accuracy,pp:m.pp,priority:m.priority,description:m.desc||text.Moves[m.id]?.desc||text.Moves[m.id]?.shortDesc||''};}
function ownInfo(mon){const p=dex.species.get(mon.details.split(',')[0]),ability=dex.abilities.get(mon.ability||mon.baseAbility),item=dex.items.get(mon.item);return {...mon,types:p.types,ability:ability.name,abilityDescription:text.Abilities[ability.id]?.desc||text.Abilities[ability.id]?.shortDesc||'',item:item.name,itemDescription:text.Items[item.id]?.desc||text.Items[item.id]?.shortDesc||'',moves:mon.moves.map(moveInfo)};}
const effectId=value=>String(value||'').replace(/^move: /,'').toLowerCase().replace(/[^a-z0-9]/g,'');
class EffectTimers {
  constructor(){this.active=new Map();this.lastMove=null;}
  event(line,ownTeam=[]){
    const p=line.split('|'),kind=p[1];
    if(kind==='move')this.lastMove={actor:p[2],id:effectId(p[3])};
    if(kind==='upkeep'){
      for(const timer of this.active.values())if(timer.max!==null){timer.min=Math.max(0,timer.min-1);timer.max=Math.max(0,timer.max-1);if(timer.min===0&&timer.max>0)timer.min=timer.max;}
      return;
    }
    const weather=kind==='-weather',field=kind==='-fieldstart',side=kind==='-sidestart';
    if(weather&&p.includes('[upkeep]'))return;
    if(kind==='-fieldend'){this.active.delete('field:'+effectId(p[2]));return;}
    if(kind==='-sideend'){this.active.delete(p[2].slice(0,2)+':'+effectId(p[3]));return;}
    if(!weather&&!field&&!side)return;
    const value=side?p[3]:p[2],id=effectId(value),key=weather?'weather':side?p[2].slice(0,2)+':'+id:'field:'+id;
    if(weather&&id==='none'){this.active.delete(key);return;}
    const actor=p.find(value=>value.startsWith('[of] '))?.slice(5)||(this.lastMove?.id===id?this.lastMove.actor:null);
    const own=actor?.startsWith('p1'),mon=own?ownTeam.find(mon=>mon.ident.replace(/^p1: /,'')===actor.replace(/^p1[ab]?: /,'')):null;
    const item=mon?effectId(mon.item):null;
    let min=null,max=null;
    const rock={raindance:'damprock',sunnyday:'heatrock',sandstorm:'smoothrock',snow:'icyrock',snowscape:'icyrock',hail:'icyrock'}[id];
    if(rock||/terrain$/.test(id)||['reflect','lightscreen','auroraveil'].includes(id)){
      const extender=rock||(/terrain$/.test(id)?'terrainextender':'lightclay');
      min=item===null?5:item===extender?8:5;max=item===null?8:min;
    }else{const duration={trickroom:5,magicroom:5,wonderroom:5,gravity:5,mudsport:5,watersport:5,fairylock:2,tailwind:4,safeguard:5,mist:5,luckychant:5,seaoffire:4,swamp:4,rainbow:4}[id];if(duration)min=max=duration;}
    const label=({raindance:'Rain',sunnyday:'Sun',snowscape:'Snow',primordialsea:'Heavy rain',desolateland:'Harsh sun',deltastream:'Strong winds'}[id]||value.replace(/^move: /,''))+(side?(p[2].startsWith('p1')?' · Your side':' · Opponent'): '');
    this.active.set(key,{label,min,max,abilityBound:['primordialsea','desolateland','deltastream'].includes(id)});
  }
  view(){return [...this.active.values()].map(timer=>({...timer}));}
}
const rosterSpecies=details=>{const name=String(details||'').split(',')[0],p=dex.species.get(name);return p.exists?p.baseSpecies:name;};
class PublicRoster {
  constructor(){this.p1=[];this.p2=[];this.appearances=[];this.slots={};}
  ownRequest(raw){
    if(raw.teamPreview)this.p1=raw.side.pokemon.map((mon,i)=>({details:mon.details,base:rosterSpecies(mon.details),selected:null,fainted:false,ownIndex:i,ident:mon.ident,condition:mon.condition}));
    else for(const mon of this.p1){const index=raw.side.pokemon.findIndex(p=>rosterSpecies(p.details)===mon.base),selected=raw.side.pokemon[index];mon.selected=Boolean(selected);mon.ownIndex=index;mon.fainted=Boolean(selected?.condition.includes('fnt'));mon.condition=selected?.condition;}
  }
  event(line){
    const p=line.split('|'),kind=p[1];
    if(kind==='poke'&&p[2]==='p2')this.p2.push({details:p[3],base:rosterSpecies(p[3])});
    if(p[2]?.startsWith('p1')&&['-damage','-heal','faint'].includes(kind)){const own=this.p1.find(m=>m.ident?.replace(/^p1[ab]?: /,'')===p[2].replace(/^p1[ab]?: /,''));if(own){own.condition=kind==='faint'?'0 fnt':p[3];own.fainted=/^0(?: |$)/.test(own.condition);}}
    if(!p[2]?.startsWith('p2'))return;
    const slot=p[2].slice(0,3);
    if(kind==='switch'||kind==='drag'){const mon={base:rosterSpecies(p[3]),ident:p[2],condition:p[4],fainted:false};this.appearances.push(mon);this.slots[slot]=mon;}
    if(kind==='replace'&&this.slots[slot]){this.slots[slot].base=rosterSpecies(p[3]);this.slots[slot].ident=p[2];}
    if(kind==='faint'&&this.slots[slot]){this.slots[slot].fainted=true;this.slots[slot].condition='0 fnt';}
    if(['-heal','-damage'].includes(kind))for(const mon of this.appearances)if(mon.ident?.replace(/^p2[ab]?: /,'')===p[2].replace(/^p2[ab]?: /,'')){mon.condition=p[3];mon.fainted=/^0(?: |$)/.test(p[3]);}
    if(kind==='swap'){const other='p2'+(+p[3]===0?'a':'b');[this.slots[slot],this.slots[other]]=[this.slots[other],this.slots[slot]];}
  }
  view(){
    const seen=new Set(this.appearances.map(mon=>mon.base));
    // An unrevealed Illusion user can still be disguised as a fifth preview species.
    const ambiguous=this.p2.some(mon=>/^(Zoroark|Zorua)/.test(mon.base)&&!seen.has(mon.base));
    const complete=seen.size===4&&!ambiguous;
    return {p1:this.p1.map(({details,selected,fainted,ownIndex,condition,ident})=>({details,selected,fainted,ownIndex,condition,ident})),p2:this.p2.map(mon=>({details:mon.details,selected:seen.has(mon.base)?true:complete?false:null,fainted:Boolean(this.appearances.findLast(p=>p.base===mon.base)?.fainted),condition:this.appearances.findLast(p=>p.base===mon.base)?.condition,ident:this.appearances.findLast(p=>p.base===mon.base)?.ident}))};
  }
}
async function importTeamInput(input,fetcher=fetch){
  if(typeof input!=='string'||!input.trim()||input.length>20000)throw Error('Enter a Poképaste link or a team under 20,000 characters.');
  let paste=input.trim(),title='Imported team';
  if(/^https?:\/\//i.test(paste)){
    let url;try{url=new URL(paste);}catch{throw Error('Enter a valid Poképaste link.');}
    if(url.protocol!=='https:'||url.hostname!=='pokepast.es'||url.port||url.username||url.password||!/^\/[a-f0-9]{16}(?:\/(?:json|raw))?\/?$/i.test(url.pathname))throw Error('Use an HTTPS link from pokepast.es.');
    const hash=url.pathname.split('/')[1];
    try{
      const response=await fetcher('https://pokepast.es/'+hash+'/json',{signal:AbortSignal.timeout(8000),redirect:'error'});
      if(!response.ok)throw Error('Unavailable');
      const reader=response.body.getReader(),chunks=[];let bytes=0;
      while(true){const {value,done}=await reader.read();if(done)break;bytes+=value.byteLength;if(bytes>100000){await reader.cancel();throw Error('Too large');}chunks.push(Buffer.from(value));}
      const data=JSON.parse(Buffer.concat(chunks).toString('utf8'));paste=data.paste;title=String(data.title||title).slice(0,120);
    }catch{throw Error('Could not read that Poképaste. Paste the team text instead.');}
  }
  if(typeof paste!=='string'||paste.length>20000)throw Error('The team text is too large or invalid.');
  const team=Teams.import(paste);if(!team||team.length!==6)throw Error('Import a complete team of six Pokémon.');
  const problems=new TeamValidator(FORMAT).validateTeam(team);if(problems)throw Error(problems.join(' '));
  return {paste:Teams.export(team,{useStatPoints:true}),title};
}

function policyIntentions(raw,choices,probabilities,field,turn,decision,seat='p2',opponent='Tinkaton'){
  if(raw.teamPreview||!Array.isArray(probabilities)||probabilities.length!==choices.length||!probabilities.every(p=>Number.isFinite(p)&&p>=0&&p<=1))return null;
  const total=probabilities.reduce((a,b)=>a+b,0);if(total<=0)return null;
  const species=mon=>String(mon?.details||'Pokémon').split(',')[0],slots=[];
  const describe=(part,slot)=>{
    const words=part.split(' '),kind=words[0],own=raw.side.pokemon[slot];
    if(kind==='pass')return {kind:'pass',key:'pass',label:'Wait',detail:'Wait',mega:false};
    if(kind==='switch'){const revive=Boolean(own?.reviving),label=(revive?'Revive ':'Switch to ')+species(raw.side.pokemon[+words[1]-1]);return {kind:revive?'revive':'switch',key:part,label,detail:label,mega:false};}
    const move=raw.active?.[slot]?.moves[+words[1]-1],label=move?.move||move?.id||'Move '+words[1],mega=words.includes('mega');
    const target=words.slice(2).find(v=>/^-?\d+$/.test(v)),number=Number(target),targetSide=number>0?(seat==='p1'?'p2':'p1'):seat,targetSlot=Math.abs(number)-1;
    const targetLabel=target&&number?(targetSide==='p1'?'Your ':opponent+'’s ')+(targetSlot===0?'left':'right')+' slot'+(field?.[targetSide]?.[targetSlot]?' · '+species(field[targetSide][targetSlot]):''):'';
    return {kind:'move',key:'move '+words[1],label,detail:label+(targetLabel?' → '+targetLabel:'')+(mega?' + Mega Evolution':''),mega};
  };
  const plans=choices.map((choice,index)=>{
    const probability=probabilities[index]/total,parts=choice.split(', '),actions=[];
    parts.forEach((part,i)=>{
      const a=describe(part,i),slot=slots[i]??={pokemon:species(raw.side.pokemon[i]),slot:i,options:new Map(),variants:new Map(),megaProbability:0};
      const option=slot.options.get(a.key)||{kind:a.kind,label:a.label,probability:0};option.probability+=probability;slot.options.set(a.key,option);
      const variant=slot.variants.get(part)||{label:a.detail,probability:0};variant.probability+=probability;slot.variants.set(part,variant);
      if(a.mega)slot.megaProbability+=probability;
      if(a.kind!=='pass')actions.push(slot.pokemon+': '+a.detail);
    });
    return {probability,actions};
  }).sort((a,b)=>b.probability-a.probability);
  const combinations=plans.slice(0,8);
  return {turn,decision,phase:raw.forceSwitch?'replacement':'move',candidateCount:choices.length,shownMass:combinations.reduce((sum,p)=>sum+p.probability,0),combinations,
    slots:slots.filter(slot=>![...slot.options.values()].every(o=>o.kind==='pass')).map(slot=>({...slot,options:[...slot.options.values()].sort((a,b)=>b.probability-a.probability),variants:[...slot.variants.values()].sort((a,b)=>b.probability-a.probability)}))};
}

// Each client always sees their own side as p1. Only channel-filtered events enter it.
const swapSeats=text=>text.replace(/\bp([12])(?=[ab]?:|\||$)/g,(_,n)=>'p'+(n==='1'?'2':'1'));
const swapRequest=raw=>JSON.parse(JSON.stringify(raw),(_,value)=>typeof value==='string'?swapSeats(value):value);
function initPerspective(target,key,seed){
  Object.assign(target,{battleKey:key,backgroundSeed:seed,state:'playing',log:[],preview:{p1:[],p2:[]},board:{preview:[],facts:[]},field:{p1:[],p2:[]},turn:0,serial:0,request:null,playerView:features.createView(),records:new Map(),adviceJobs:new Map(),lastAction:Date.now(),started:Date.now(),touched:Date.now(),effectTimers:new EffectTimers(),roster:new PublicRoster()});
}
function reviewRecord(record){
  if(record.summary)return record.summary;
  if(!record.choice)return null;
  const selected=policyIntentions(record.raw,[record.choice],[1],record.field,record.turn,record.id,'p1',record.opponent==='Tinkaton'?'Tinkaton':'Opponent')?.combinations[0]?.actions||[];
  if(!record.probabilities)return {turn:record.turn,decision:record.id,phase:record.raw.forceSwitch?'replacement':'move',chosen:selected,pending:!record.failed,unavailable:Boolean(record.failed)};
  const total=record.probabilities.reduce((a,b)=>a+b,0),index=record.choices.indexOf(record.choice),best=record.probabilities.reduce((best,p,i)=>p>record.probabilities[best]?i:best,0);
  const recommendation=policyIntentions(record.raw,[record.choices[best]],[1],record.field,record.turn,record.id,'p1',record.opponent==='Tinkaton'?'Tinkaton':'Opponent')?.combinations[0]?.actions||[];
  return {turn:record.turn,decision:record.id,phase:record.raw.forceSwitch?'replacement':'move',chosen:selected,recommended:recommendation,chosenProbability:record.probabilities[index]/total,recommendedProbability:record.probabilities[best]/total,difference:Math.max(0,(record.probabilities[best]-record.probabilities[index])/total),sameChoice:record.choice===record.choices[best]};
}
function finalizeRecord(record){
  if(!record?.choice||!record.probabilities)return;
  record.summary=reviewRecord(record);delete record.raw;delete record.choices;delete record.field;delete record.probabilities;
}
class Battle {
  constructor(team,opponent,infer,onEnd,{adviceEnabled=false,playerName='Player 1',openSheets=false,logLimit=50000}={}){
    initPerspective(this,randomUUID(),randomInt(0x100000000));
    this.adviceEnabled=adviceEnabled;this.isPvP=Boolean(opponent.isHuman);this.opponentName=this.isPvP?(opponent.username||'Player 2'):'Tinkaton';
    this.maxLogLines=logLimit;this.encoder=openSheets?otsFeatures:features;
    this.engineNames={p1:this.isPvP?playerName:'You',p2:this.opponentName};
    this.botView=features.createView();
    if(openSheets){this.openSheets={p1:publicSheet(team),p2:publicSheet(opponent.packed)};this.playerView.sheet=otsSheet(Teams.unpack(opponent.packed));this.botView.sheet=otsSheet(Teams.unpack(team));}this.infer=infer;this.onEnd=onEnd;this.botPending=null;
    this.stream=new BattleStream();this.channels=getPlayerStreams(this.stream);this.root=this;this.writeChoice=choice=>this.channels.p1.write(choice);
    if(this.isPvP){
      this.peer=Object.create(Battle.prototype);initPerspective(this.peer,this.battleKey,this.backgroundSeed);
      Object.assign(this.peer,{root:this,isPvP:true,opponentName:playerName,inferenceSeat:'p2',encoder:this.encoder,infer:msg=>infer({...msg,seat:'p2'}),writeChoice:choice=>this.channels.p2.write(choice)});
    }
    if(this.peer&&openSheets){this.peer.openSheets={p1:this.openSheets.p2,p2:this.openSheets.p1};this.peer.playerView.sheet=otsSheet(Teams.unpack(team));}
    for(const seat of ['p1','p2'])this.consume(seat).catch(()=>this.finish('Battle stopped. Please start a new battle.'));
    for(const seat of ['omniscient','spectator','p3','p4'])(async()=>{for await(const _ of this.channels[seat]){}})().catch(()=>{});
    this.channels.omniscient.write(`>start ${JSON.stringify({formatid:FORMAT})}\n>player p1 ${JSON.stringify({name:this.isPvP?playerName:'You',team})}\n>player p2 ${JSON.stringify({name:this.opponentName,team:opponent.packed})}`);
  }
  async consume(seat){
    const human=seat==='p1'||this.isPvP,view=seat==='p1'?this:this.peer;
    for await(const chunk of this.channels[seat])for(const original of chunk.split('\n')){
      if(this.state!=='playing')return;
      const line=human&&seat==='p2'?swapSeats(original):original;
      if(line.startsWith('|request|')){
        const raw=JSON.parse(original.slice(9));
        if(raw.wait){if(human)view.request=null;continue;}
        if(human){
          const own=seat==='p2'?swapRequest(raw):raw;
          view.roster.ownRequest(own);
          view.ownTeam=own.side.pokemon.map(mon=>({...ownInfo(mon),maxhp:Number(mon.condition.split(' ')[0].split('/')[1])||view.ownTeam?.find(old=>old.ident===mon.ident)?.maxhp||0}));
          view.request={id:++view.serial,raw:own,choices:enumerate(own,view.board)};view.lastAction=Date.now();view.requestAdvice();
        }else{
          const encoded=this.encoder.encode(this.botView,normalizeRequest(raw,'p2'));
          this.intentions=null;this.botPending={id:randomUUID(),choices:encoded.choices,raw,turn:this.botView.context.turn,decision:(this.botDecision||0)+1};this.botDecision=this.botPending.decision;
          this.infer({id:this.botPending.id,observation:encoded.observation,actions:encoded.actions,action_classes:encoded.action_classes});
        }
        continue;
      }
      if(line.startsWith('|error|')){if(!human)throw Error('Policy choice failed');view.error=line.replace('|error|','');continue;}
      if(line.startsWith('|showteam|')||/^\|(t:|player|uhtml|uhtmlchange|seed|debug|init|title|sentchoice)\|/.test(line))continue;
      if(!human)this.encoder.update(this.botView,line);
      else{
        if(line.startsWith('|')&&line!=='|')view.encoder.update(view.playerView,line);
        updateBoard(view.board,line);view.publicEvent(line);
        if(line.startsWith('|win|')||line==='|tie'){
          view.sawEnd=true;this.terminal=true;this.winnerSeat=original==='|tie'?null:Object.keys(this.engineNames).find(seat=>this.engineNames[seat]===original.slice(5));
          if(!this.peer||this.sawEnd&&this.peer.sawEnd)this.finish(line==='|tie'?'Draw':this.isPvP?original.slice(5)+' won!':line.slice(5)==='You'?'You won!':'Tinkaton won.');
        }
      }
    }
  }
  publicEvent(line){
    (this.roster??=new PublicRoster()).event(line);
    (this.effectTimers??=new EffectTimers()).event(line,this.ownTeam);
    const p=line.split('|'),kind=p[1],side=p[2]?.slice(0,2),slot=/^p[12][ab]:/.test(p[2]||'')?(p[2][2]==='b'?1:0):-1;
    const fieldMon=ident=>{const at=/^p[12][ab]:/.test(ident||'')?this.field[ident.slice(0,2)]?.[ident[2]==='b'?1:0]:null;return at&&at.ident.replace(/^p[12][ab]?: /,'')===ident.replace(/^p[12][ab]?: /,'')?at:null;};
    if(kind==='poke'&&this.preview[p[2]])this.preview[p[2]].push(p[3]);
    if(kind==='turn'){this.turn=Number(p[2]);if(this.intentions?.turn!==this.turn)this.intentions=null;}
    if(['switch','drag','replace'].includes(kind)){const previous=kind==='replace'?this.field[side]?.[slot]:null;this.field[side][slot]={...previous,ident:p[2],details:p[3],condition:p[4]||previous?.condition,fainted:false,boosts:previous?.boosts||{}};}
    const mon=fieldMon(p[2]);
    if(['turn','upkeep'].includes(kind))for(const m of [...this.field.p1,...this.field.p2])if(m)m.protection='';
    if(mon){
      if(['-damage','-heal','-sethp'].includes(kind))mon.condition=p[3];
      if(kind==='-heal'&&!/^0(?: |$)/.test(p[3]))mon.fainted=false;
      if(kind==='-heal'&&p.some(v=>v.includes('Revival Blessing')))mon.status='';
      if(kind==='faint'){mon.condition='0 fnt';mon.fainted=true;}
      if(['-singleturn','-activate'].includes(kind)&&/^(?:move: )?(Protect|Detect|Spiky Shield|King.s Shield|Baneful Bunker|Silk Trap|Burning Bulwark|Obstruct|Max Guard|Wide Guard|Quick Guard)$/.test(p[3]||'')){mon.protection=p[3].replace('move: ','');if(/Wide Guard|Quick Guard/.test(p[3]))for(const m of this.field[side])if(m)m.protection=mon.protection;}
      if(kind==='-status')mon.status=p[3];if(kind==='-curestatus')mon.status='';
      if(kind==='-boost'||kind==='-unboost')mon.boosts[p[3]]=(mon.boosts[p[3]]||0)+(kind==='-boost'?1:-1)*Number(p[4]);
      if(kind==='-clearboost')mon.boosts={};
      if(kind==='detailschange')mon.details=p[3];
      if(kind==='move'){mon.moves??=[];if(!mon.moves.includes(p[3]))mon.moves.push(p[3]);}
      if(kind==='-ability')mon.ability=p[3];
      if(kind==='-item')mon.item=p[3];
      if(kind==='-enditem'){mon.item=p[3];mon.itemUsed=true;}
      if(kind==='-start'){mon.volatiles??=[];if(!mon.volatiles.includes(p[3]))mon.volatiles.push(p[3]);}
      if(kind==='-end')mon.volatiles=mon.volatiles?.filter(v=>v!==p[3]);
    }
    if(kind==='-sethp')for(let i=2;i+1<p.length;i+=2){const target=p[i],targetSide=target.slice(0,2),affected=fieldMon(target);if(affected)affected.condition=p[i+1];if(targetSide==='p1'){const own=this.ownTeam?.find(m=>m.ident.replace(/^p1: /,'')===target.replace(/^p1[ab]?: /,''));if(own)own.condition=p[i+1];}}
    if(side==='p1'&&this.ownTeam){const own=this.ownTeam.find(m=>m.ident.replace(/^p1: /,'')===p[2]?.replace(/^p1[ab]?: /,''));if(own&&['-damage','-heal','-sethp','switch','drag','faint'].includes(kind))own.condition=kind==='faint'?'0 fnt':p[['switch','drag'].includes(kind)?4:3];}
    if(kind==='swap'&&slot>=0&&[0,1].includes(+p[3]))[this.field[side][slot],this.field[side][+p[3]]]=[this.field[side][+p[3]],this.field[side][slot]];
    if(kind==='-weather')this.weather=p[2]==='none'?'':p[2];
    if(kind==='-fieldstart'){this.effects??=[];if(!this.effects.includes(p[2]))this.effects.push(p[2]);}
    if(kind==='-fieldend')this.effects=this.effects?.filter(effect=>effect!==p[2]);
    this.terrain=this.effects?.find(effect=>/Terrain/.test(effect))||'';
    if(line.startsWith('|')&&!['','request'].includes(kind)){this.log.push(line);if(this.log.length>(this.root?.maxLogLines||50000))this.finish('Battle ended after reaching the log limit.');}
  }
  choose(id,index){
    if(this.state!=='playing'||!this.request||id!==this.request.id)throw Error('The turn changed. Please choose again.');
    if(!Number.isInteger(index)||!this.request.choices[index])throw Error('Choose a legal action.');
    const choice=this.request.choices[index],record=this.records.get(id);if(record){record.choice=choice;finalizeRecord(record);}
    this.request=null;this.lastAction=Date.now();this.writeChoice(choice);this.error='';
  }
  requestAdvice(){
    const req=this.request;if(this.state!=='playing'||!req||req.raw.teamPreview||this.records.has(req.id))return;
    if(this.records.size>=512){this.root.finish('Battle ended after reaching the decision limit.');return;}
    const encoded=this.encoder.encode(this.playerView,normalizeRequest(req.raw,'p1'));
    const record={id:req.id,raw:req.raw,choices:encoded.choices,field:structuredClone(this.field),turn:this.playerView.context.turn,opponent:this.opponentName};this.records.set(req.id,record);
    const id=randomUUID();this.adviceJobs.set(id,record);
    const reset=this.lastAdviceRequest!==req.id-1;this.lastAdviceRequest=req.id;
    this.infer({type:'advice',id,reset,observation:encoded.observation,actions:encoded.actions,action_classes:encoded.action_classes});
  }
  adviceChoice(msg){
    const record=this.adviceJobs.get(msg.id);if(!record)return;this.adviceJobs.delete(msg.id);
    if(Array.isArray(msg.probabilities)&&msg.probabilities.length===record.choices.length&&msg.probabilities.every(p=>Number.isFinite(p)&&p>=0&&p<=1)&&msg.probabilities.some(p=>p>0)){
      record.probabilities=msg.probabilities;
      if(this.request?.id===record.id){const info=policyIntentions(record.raw,record.choices,msg.probabilities,record.field,record.turn,record.id,'p1',this.isPvP?'Opponent':'Tinkaton');this.advice=info?{...info,requestId:record.id}:null;}
    }
    if(!record.probabilities)record.failed=true;finalizeRecord(record);
    this.root.completeEnd();
  }
  botChoice(msg){if(msg.type==='advice')return (msg.seat==='p2'?this.peer:this)?.adviceChoice(msg);if(this.state!=='playing'||this.botPending?.id!==msg.id)return;const pending=this.botPending,choice=pending.choices[msg.index];if(!choice)return this.finish('Battle stopped.');this.intentions=policyIntentions(pending.raw,pending.choices,msg.probabilities,this.field,pending.turn,pending.decision);this.botPending=null;this.channels.p2.write(choice);}
  finish(result){
    if(this.root&&this.root!==this)return this.root.finish(result);
    if(this.state!=='playing')return;
    for(const view of [this,this.peer].filter(Boolean)){view.state='finished';view.result=result;view.request=null;}
    this.botPending=null;this.stream.writeEnd();this.completeEnd();
    if(!this.endComplete)this.endTimer=setTimeout(()=>this.completeEnd(true),10000).unref();
  }
  completeEnd(force=false){
    if(this.state!=='finished'||this.endComplete)return;
    if(!force&&(this.adviceJobs?.size||this.peer?.adviceJobs?.size))return;
    if(force)for(const view of [this,this.peer].filter(Boolean)){for(const record of view.adviceJobs.values())record.failed=true;view.adviceJobs.clear();}
    this.endComplete=true;clearTimeout(this.endTimer);this.onEnd?.();
  }
  view(){return {...(this.openSheets?{openSheets:this.openSheets}:{}),battleKey:this.battleKey,backgroundSeed:this.backgroundSeed,opponentName:this.opponentName,mode:this.isPvP?'pvp':'bot',...(this.state==='finished'?{analysis:{state:this.adviceJobs?.size?'pending':'complete',turns:[...this.records.values()].map(reviewRecord).filter(Boolean)}}:{}),logStart:Math.max(0,this.log.length-600),logTotal:this.log.length,state:this.state,result:this.result,turn:this.turn,preview:this.preview,roster:this.roster?.view(),field:this.field,weather:this.weather,terrain:this.terrain,effects:this.effects||[],effectTimers:this.effectTimers?.view()||[],ownTeam:this.ownTeam||[],log:this.log.slice(-600),request:this.request,error:this.error,remainingSeconds:Math.max(0,180-Math.floor((Date.now()-this.lastAction)/1000))};}
}

function archiveBattle(battle){
  const save=view=>{const data=view.view();return {log:view.log,battleKey:view.battleKey,state:'finished',result:view.result,backgroundSeed:view.backgroundSeed,opponentName:view.opponentName,view:()=>structuredClone(data)};};
  return {...save(battle),winnerSeat:battle.winnerSeat,terminal:battle.terminal,turn:battle.turn,...(battle.peer?{peer:save(battle.peer)}:{})};
}
function resourceAvailable(){
  try{const available=Number(fs.readFileSync('/proc/meminfo','utf8').match(/MemAvailable:\s+(\d+)/)[1]);return available>=1536*1024;}catch{return process.platform!=='linux';}
}
function createService({teams,infer,ready=()=>true,resources=resourceAvailable,primaryBusy=()=>false,BattleType=Battle}={}){
  const sessions=new Map(),active=new Map(),invites=new Map();let failed=false;const validator=new TeamValidator(FORMAT);
  const leaders=()=>[...sessions.values()].filter(s=>s.state==='queued'&&s.seat!=='p2');
  const perspective=s=>s.seat==='p2'?s.battle?.peer:s.battle;
  function pump(){
    while(!failed&&active.size<MAX_ACTIVE_BATTLES&&ready()&&resources()&&!primaryBusy()){
      const entry=leaders()[0];if(!entry)return;
      const members=entry.pair?[entry,entry.pair]:[entry],battleId=randomUUID();active.set(battleId,entry);
      const ownTeam=entry.team,opponent=entry.pair?{packed:entry.pair.team,isHuman:true,username:entry.pair.identity?.username}:teams[randomInt(teams.length)];
      const series={id:randomUUID(),bestOf:entry.bestOf,score:{p1:0,p2:0},games:[],complete:false,started:Date.now()};
      for(const member of members){member.series=series;member.team=null;}
      function launch(){
        members.forEach(s=>s.state='playing');infer({type:'start',battle:battleId});
        const battle=new BattleType(ownTeam,opponent,msg=>infer({...msg,battle:battleId}),()=>{
          series.games.push(archiveBattle(battle));
          if(battle.winnerSeat)series.score[battle.winnerSeat]++;
          if(!failed)infer({type:'release',battle:battleId});
          const continueSet=series.bestOf===3&&battle.terminal&&!series.cancelled&&Math.max(...Object.values(series.score))<2&&series.games.length<5&&series.games.reduce((n,g)=>n+g.log.length,0)<50000;
          if(continueSet){launch();return;}
          series.complete=true;
          members.forEach(s=>{s.state='finished';s.finished=Date.now();});active.delete(battleId);
          setTimeout(pump,1000).unref();
        },{adviceEnabled:entry.adviceEnabled,playerName:entry.identity?.username||'Player 1',openSheets:entry.bestOf===3,logLimit:50000-series.games.reduce((n,g)=>n+g.log.length,0)});
        for(const member of members)member.battle=battle;
      }
      launch();
    }
  }
  function seriesView(s){
    const set=s.series;if(!set||set.bestOf!==3)return {};
    const own=s.seat==='p2'?'p2':'p1',foe=own==='p1'?'p2':'p1';
    return {series:{id:set.id,bestOf:3,game:set.games.length+(set.complete?0:1),score:{you:set.score[own],opponent:set.score[foe]},complete:set.complete,cancelled:Boolean(set.cancelled),games:set.games.map((b,i)=>({number:i+1,battleKey:b.battleKey,result:b.winnerSeat?(b.winnerSeat===own?'Won':'Lost'):b.terminal?'Draw':'Ended',turns:b.turn}))}};
  }
  function gameView(owner,number){
    const s=sessions.get(owner),game=s?.series?.games[Number(number)-1];
    if(!Number.isInteger(Number(number))||!game)throw Object.assign(Error('Completed game not found.'),{status:404});
    return {...(s.seat==='p2'?game.peer:game).view(),...seriesView(s),archivedGame:Number(number),adviceEnabled:false,intentionsEnabled:false};
  }
  function statusView(owner){
    const s=sessions.get(owner);if(!s)return {state:'idle',available:!failed&&ready()&&resources()&&!primaryBusy(),queued:leaders().length};
    s.touched=Date.now();const b=perspective(s);
    if(b){b.touched=Date.now();return {...b.view(),...seriesView(s),intentionsEnabled:s.intentionsEnabled,adviceEnabled:s.adviceEnabled,...(s.intentionsEnabled&&s.mode!=='pvp'?{intentions:b.state==='playing'&&b.intentions?.turn===b.turn?b.intentions:null}:{}),...(s.adviceEnabled?{advice:b.state==='playing'&&b.request&&b.advice?.requestId===b.request.id?b.advice:null}:{})};}
    if(s.state==='waiting')return {state:'waiting',mode:'pvp',bestOf:s.bestOf,...(s.target?{targetUsername:s.target.username}:{code:s.code}),expiresAt:s.created+600000,adviceEnabled:s.adviceEnabled,intentionsEnabled:false};
    if(s.state==='cancelled')return {state:'cancelled',message:s.message};
    return {state:s.state,mode:s.mode,intentionsEnabled:s.intentionsEnabled,adviceEnabled:s.adviceEnabled,position:leaders().indexOf(s.seat==='p2'?s.pair:s)+1,paused:!resources()||primaryBusy()};
  }
  function inbox(identity){return identity?[...invites.values()].filter(s=>s.state==='waiting'&&s.target?.id===identity.id&&Date.now()-s.created<=600000).map(s=>({code:s.code,from:s.identity.username,bestOf:s.bestOf,expiresAt:s.created+600000})):[];}
  function status(owner,identity){return {...statusView(owner),incoming:inbox(identity)};}
  function decline(owner,code,identity){
    if(!identity)throw Object.assign(Error('Sign in to respond to challenges.'),{status:401});
    const host=invites.get(code);
    if(!host||host.target?.id!==identity.id||Date.now()-host.created>600000)throw Object.assign(Error('Challenge not found or expired.'),{status:404});
    invites.delete(code);host.state='cancelled';host.message=identity.username+' declined your challenge.';host.team=null;host.finished=Date.now();
    return status(owner,identity);
  }
  function create(owner,paste,intentionsEnabled=false,adviceEnabled=false,{mode='bot',code=null,identity=null,target=null,bestOf=1}={}){
    if(![1,3].includes(bestOf))throw Error('Choose best of one or best of three.');
    if(typeof intentionsEnabled!=='boolean')throw Error('Choose a valid intentions setting.');
    if(typeof adviceEnabled!=='boolean')throw Error('Choose a valid advice setting.');
    if(target&&(!identity||mode!=='pvp'||code))throw Error('Sign in and choose a username challenge.');
    if(target?.id===identity?.id&&target)throw Error('Choose another user to challenge.');
    if(target&&inbox(target).length>=4)throw Object.assign(Error('This user already has several pending challenges. Try again later.'),{status:429});
    if(!['bot','pvp'].includes(mode))throw Error('Choose a valid opponent.');
    if(failed||!ready())throw Object.assign(Error('Simulator is warming up. Try again shortly.'),{status:503});
    const previous=sessions.get(owner);if(previous&&(previous.series&&!previous.series.complete||!['finished','cancelled'].includes(previous.battle?.state||previous.state)))throw Error('You already have a battle or queue entry.');
    let host;if(mode==='pvp'&&code){
      if(typeof code!=='string'||!/^[a-f0-9]{32}$/.test(code))throw Error('Use a valid challenge link.');
      host=invites.get(code);if(!host||host.state!=='waiting'||Date.now()-host.created>600000)throw Error('This challenge has expired or has already been joined.');
      if(host.target&&host.target.id!==identity?.id)throw Object.assign(Error('This challenge is for another account.'),{status:403});
      if(host.owner===owner)throw Error('Another player must join your challenge.');
    }
    pump();if((mode==='bot'||host)&&leaders().length>=MAX_QUEUED_BATTLES)throw Object.assign(Error('The battle queue is full. Please try again later.'),{status:429});
    if(mode==='pvp'&&!host&&invites.size>=16)throw Object.assign(Error('Too many open challenges. Try again shortly.'),{status:429});
    if(typeof paste!=='string'||paste.length>20000)throw Error('Choose a saved team under 20,000 characters.');
    const team=Teams.import(paste);if(!team||team.length!==6)throw Error('Choose a complete team of six Pokémon.');
    const problems=validator.validateTeam(team);if(problems)throw Error(problems.join(' '));
    const finished=[...sessions.entries()].filter(([,s])=>['finished','cancelled'].includes(s.state));while(finished.length>=24)sessions.delete(finished.shift()[0]);
    const entry={owner,identity,target,bestOf:host?host.bestOf:bestOf,team:Teams.pack(team),mode,seat:host?'p2':'p1',state:mode==='pvp'&&!host?'waiting':'queued',created:Date.now(),touched:Date.now(),intentionsEnabled:mode==='pvp'?false:intentionsEnabled,adviceEnabled};
    if(entry.state==='waiting'){entry.code=randomUUID().replace(/-/g,'');invites.set(entry.code,entry);}
    if(host){invites.delete(code);host.pair=entry;entry.pair=host;host.state='queued';}
    sessions.set(owner,entry);pump();return status(owner);
  }
  function cancel(owner){
    const s=sessions.get(owner);if(s?.series&&!s.series.complete){s.series.cancelled=true;s.battle.finish(s.mode==='pvp'?(s.identity?.username||(s.seat==='p2'?'Player 2':'Player 1'))+' forfeited the set.':'You forfeited the set.');return status(owner);}
    if(s?.battle?.state==='playing'){if(s.series)s.series.cancelled=true;s.battle.finish(s.mode==='pvp'?(s.identity?.username||(s.seat==='p2'?'Player 2':'Player 1'))+' forfeited.':'You forfeited.');return status(owner);}
    if(s?.code)invites.delete(s.code);
    if(s?.pair&&!s.battle){s.pair.state='cancelled';s.pair.message='The other player cancelled the challenge.';s.pair.team=null;s.pair.finished=Date.now();s.pair.pair=null;}
    sessions.delete(owner);pump();return {state:'idle'};
  }
  function setIntentions(owner,enabled){if(typeof enabled!=='boolean')throw Error('Choose a valid intentions setting.');const s=sessions.get(owner);if(!s)throw Error('Start a battle before changing live intentions.');if(s.mode==='pvp'&&enabled)throw Error('Live intentions are available against Tinkaton only.');s.intentionsEnabled=enabled;return status(owner);}
  function setAdvice(owner,enabled){if(typeof enabled!=='boolean')throw Error('Choose a valid advice setting.');const s=sessions.get(owner);if(!s)throw Error('Start a battle before changing advice.');s.adviceEnabled=enabled;return status(owner);}
  function tick(){
    const now=Date.now();
    for(const [owner,s] of sessions){
      const b=s.battle,view=perspective(s);
      if(b?.state==='playing'&&(view.request&&now-view.lastAction>180000||now-(s.series?.started||b.started)>45*60000))b.finish('Battle ended after inactivity.');
      if(s.state==='waiting'&&now-s.created>600000)cancel(owner);
      if(s.state==='queued'&&now-s.touched>60000)cancel(owner);
      if(['finished','cancelled'].includes(s.state)&&now-s.finished>15*60000)sessions.delete(owner);
    }
    pump();
  }
  return {status,gameView,inbox,decline,create,cancel,tick,setIntentions,setAdvice,download:(owner,number)=>{const s=sessions.get(owner)||{},game=number?s.series?.games[Number(number)-1]:s.battle,b=s.seat==='p2'?game?.peer:game;if(b?.state!=='finished')throw Error('Finish the battle before downloading its log.');return {log:b.log,result:b.result,backgroundSeed:b.backgroundSeed,opponentName:b.opponentName};},choose:(owner,id,index,battleKey)=>{const b=perspective(sessions.get(owner)||{});if(!b)throw Error('No active battle.');if(battleKey&&battleKey!==b.battleKey)throw Error('The game changed. Please choose again.');b.choose(id,index);},botChoice:msg=>active.get(msg.battle)?.battle?.botChoice(msg),fail:()=>{failed=true;for(const entry of [...active.values()]){entry.battle?.finish('Simulator disconnected. Please start a new battle.');entry.battle?.completeEnd(true);}}};
}

async function main(){
  const manifest=JSON.parse(fs.readFileSync('artifacts/serving-stage5/manifest.json'));
  const teams=JSON.parse(fs.readFileSync(manifest.teams));let ready=false,busy=false;
  const worker=spawn(process.env.PYTHON||'python3',['-m','vgc_pipeline.web_policy5'],{stdio:['pipe','pipe','inherit']});
  const infer=msg=>worker.stdin.write(JSON.stringify(msg)+'\n');
  const service=createService({teams,infer,ready:()=>ready,primaryBusy:()=>busy});
  readline.createInterface({input:worker.stdout}).on('line',line=>{try{const msg=JSON.parse(line);if(msg.type==='ready'){ready=true;console.log('Stage 5 web policy ready');}else service.botChoice(msg);}catch{service.fail();process.exit(1);}});
  worker.on('exit',()=>{service.fail();process.exit(1);});worker.on('error',()=>process.exit(1));
  worker.stdin.on('error',()=>{service.fail();process.exit(1);});
  // Refresh jobs have priority: do not admit battles while any one is running.
  const refresh=()=>execFile('/usr/bin/systemctl',['list-units','--state=activating,active','--type=service','--no-legend','--plain'],{timeout:3000},(error,stdout)=>{busy=Boolean(error)||/^\s*tinkatool-(?:daily|tournaments(?:-live)?|ladder)\.service\s/m.test(stdout||'');});
  if(process.platform==='linux'){refresh();setInterval(refresh,10000).unref();}
  setInterval(()=>service.tick(),2000).unref();
  let importing=0;
  const server=http.createServer(async(req,res)=>{
    const send=(status,body)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(body));};
    const token=req.headers['x-tinkaton-owner'];if(typeof token!=='string'||!/^[a-f0-9]{64}$/.test(token))return send(403,{error:'Invalid battle session.'});
    // These headers are rebuilt by the authenticated website proxy, never forwarded from clients.
    const id=req.headers['x-tinkaton-account'],username=req.headers['x-tinkaton-username'];
    const identity=typeof id==='string'&&/^[a-f0-9-]{36}$/.test(id)&&typeof username==='string'&&/^[a-z0-9_]{3,24}$/.test(username)?{id,username}:null;
    const owner=identity?'account:'+identity.id:token;
    const url=new URL(req.url,'http://localhost');
    try{
      if(req.method==='GET'&&url.pathname==='/game')return send(200,service.gameView(owner,Number(url.searchParams.get('number'))));
      if(req.method==='GET'&&req.url==='/inbox')return send(200,{incoming:service.inbox(identity)});
      if(req.method==='GET'&&req.url==='/session')return send(200,service.status(owner,identity));
      if(req.method==='GET'&&url.pathname==='/log')return send(200,service.download(owner,url.searchParams.get('game')));
      if(req.method!=='POST')return send(404,{error:'Not found.'});
      let body='';for await(const chunk of req){body+=chunk;if(body.length>24000)return send(413,{error:'Team is too large.'});}
      const data=JSON.parse(body||'{}');
      if(req.url==='/import'){
        if(importing>=2)throw Object.assign(Error('Team import is busy. Try again shortly.'),{status:429});
        importing++;try{return send(200,await importTeamInput(data.text));}finally{importing--;}
      }
      if(req.url==='/session')return send(200,service.create(owner,data.paste,data.intentionsEnabled??false,data.adviceEnabled??false,{mode:data.mode??'bot',bestOf:data.bestOf??1,code:data.code??null,identity,target:req.headers['x-tinkaton-target']?{id:req.headers['x-tinkaton-target'],username:req.headers['x-tinkaton-target-name']}:null}));
      if(req.url==='/decline')return send(200,service.decline(owner,data.code,identity));
      if(req.url==='/intentions')return send(200,service.setIntentions(owner,data.enabled));
      if(req.url==='/advice')return send(200,service.setAdvice(owner,data.enabled));
      if(req.url==='/cancel')return send(200,service.cancel(owner));
      if(req.url==='/choice'){
        const s=service.status(owner);if(s.state!=='playing')throw Error('No active battle.');
        // Owner lookup remains inside this service; no user-supplied room identifiers.
        service.choose(owner,data.id,data.index,data.battleKey);return send(200,service.status(owner,identity));
      }
      send(404,{error:'Not found.'});
    }catch(error){send(error.status||400,{error:error.message});}
  });
  server.requestTimeout=10000;server.headersTimeout=10000;server.listen(Number(process.env.BATTLE_PORT||3002),'127.0.0.1');
  process.on('SIGTERM',()=>{worker.kill();process.exit(0);});
}
if(require.main===module)main().catch(()=>process.exit(1));
module.exports={Battle,createService,resourceAvailable,EffectTimers,importTeamInput,PublicRoster,policyIntentions,reviewRecord,swapRequest,swapSeats,publicSheet};
