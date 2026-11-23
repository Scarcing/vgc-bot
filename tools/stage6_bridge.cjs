/* Local player-stream adapter. Showdown is MIT licensed; see vendor/pokemon-showdown/LICENSE.
 * Observation/action functions receive only a player's request and channel-filtered events.
 * No listening socket, authentication, or public Showdown connection is used.
 */
'use strict';
const path = require('path');
const fs = require('fs');
const readline = require('readline');
const {BattleStream, getPlayerStreams, Teams, TeamValidator, Dex} = require('../vendor/pokemon-showdown/dist/sim');
const FORMAT = 'gen9championsvgc2026regmc';
const dex = Dex.mod('champions');
const featuresV2 = require('./features_v2.cjs')(dex);
const tactics = require('./tactics_v3.cjs')(dex);
const features4=require('./features_v4.cjs')(dex);
const corrected=require('./tactics_train5.cjs')(dex),typed5=require('./features_v6.cjs')(dex),v2fixed=require('./features_v2_corrected.cjs')(dex),mechanics=require('./mechanics_v5.cjs')(dex);
const priors=JSON.parse(fs.readFileSync(path.join(__dirname,'../data/usage/2026-09/priors.json'),'utf8'));
const beliefTools=require('./beliefs_v5.cjs')(dex,priors);
const ots=require('./ots_v6.cjs')(dex);
let publicSheets={},match={},setMemory={},gameActions={};
let contexts5={},trackers={},scenario=null,scenarioApplied=false,baselineSeats=['p1','p2'];
let contexts = {}, exposeAudit = false;
const emit = message => {
  if (message.type === 'request') {
    if(baselineSeats.includes(message.seat)){
    const extra=tactics.encode(message.evidence.request,message.evidence.board,contexts[message.seat],message.choices);
    message.observation.push(...extra.observation);
    message.actions.forEach((action,i)=>action.push(...extra.actions[i]));
    message.tactical=extra.tactical;message.action_classes=extra.action_classes;message.potential=extra.potential;
    const v4=features4.encode(message.evidence.request,message.evidence.board,contexts[message.seat],message.choices);
    message.observation.push(...v4.observation);message.actions.forEach((a,i)=>a.push(...v4.actions[i]));
    message.teacher_v4=v4.teacher;
    message.baseline4={observation:message.observation,actions:message.actions,action_classes:message.action_classes};
    }
    const request=message.evidence.request,board=message.evidence.board,ctx=contexts5[message.seat];
    ots.apply(ctx,request,publicSheets[message.seat]);
    const beliefs=trackers[message.seat].snapshot(request,ctx),fresh=corrected.encode(request,board,ctx,message.choices);
    const typed=typed5.encode(request,board,ctx,message.choices,fresh);
    const enemy=request.side.id==='p1'?'p2':'p1';
    const vectorBeliefs=board.preview.filter(x=>x.startsWith(enemy+'|')).flatMap(x=>{
      const species=dex.species.get(x.split('|')[1].split(',')[0]);
      const b=beliefs[species.baseSpecies]||beliefTools.posterior(species.name,{...ots.find(publicSheets[message.seat],species.name),itemKnown:true},ctx,enemy,Object.values(trackers[message.seat].constraints).flat());
      return b?[b.item_probabilities.choicescarf||0,Number(Object.keys(b.item_probabilities).length===1),Number(Object.keys(b.ability_probabilities).length===1),
        b.effective_speed_range[0]/300,b.effective_speed_range[1]/300,b.effective_speed_mean/300,Math.min(1,b.observations/8),
        b.ability_probabilities.swiftswim||0,b.ability_probabilities.chlorophyll||0,b.ability_probabilities.unburden||0,b.ability_probabilities.levitate||0,1]:Array(12).fill(0);
    });
    const actionExtra=choice=>{
      if(choice.startsWith('team '))return Array(64).fill(0);
      const output=[];
      choice.split(', ').forEach((part,i)=>{
        const p=part.split(' '),v=Array(32).fill(0);
        if(p[0]==='move'){
          const selected=request.active?.[i]?.moves[Number(p[1])-1];
          const actor=corrected.entity(request.side.pokemon[i],ctx,request.side.id+(i?'b':'a'),true,p.includes('mega'));
          const m=mechanics.resolve(dex.moves.get(selected.id||selected.move),actor,ctx);
          const types=['Normal','Fire','Water','Electric','Grass','Ice','Fighting','Poison','Ground','Flying','Psychic','Bug','Rock','Ghost','Dragon','Dark','Steel','Fairy'];
          const values=[...types.map(t=>Number(m.type===t)),m.basePower/150,typeof m.accuracy==='number'?m.accuracy/100:1,(m.priority||0)/5,
            Number(m.category==='Physical'),Number(m.category==='Special'),Number(m.category==='Status'),Number(m.self?.volatileStatus==='mustrecharge'),
            -(m.self?.boosts?.spa||0)/6,Number(m.typeChanged),Number(m.unresolvedTypeCallback),Number(!!m.flags?.sound),Number(!!m.selfSwitch),Number(actor.types.includes(m.type)),Number(!!m.typeChangerBoosted)];
          values.forEach((x,j)=>v[j]=x);
        }
        output.push(...v);
      });
      while(output.length<64)output.push(0);return output;
    };
    message.observation=[...observation(request,message.evidence.history,board),...v2fixed.observation(request,board),...fresh.observation,...typed.observation,...vectorBeliefs];
    message.observation.push(...ots.extras(request,board,publicSheets[message.seat],match,vector,flatten));
    message.actions=message.choices.map((c,i)=>[...vector(actionTokens(c,request),128),...v2fixed.action(c,request,board,ctx),...fresh.actions[i],...typed.actions[i],...actionExtra(c)]);
    message.action_classes=fresh.action_classes;message.tactical=fresh.tactical;message.teacher_v5=typed.teacher;message.potential=fresh.potential;
    if(message.observation.length!==3945||message.actions.some(a=>a.length!==532))throw Error('Stage five dimensions differ');
    if(!message.observation.every(Number.isFinite)||message.actions.some(a=>!a.every(Number.isFinite)))throw Error('Nonfinite stage five features');
    if(!exposeAudit)delete message.evidence;
  }
  process.stdout.write(JSON.stringify(message)+'\n');
};
let stream, channels, generation = 0, serial = 0, audit = false, baselineMetadata = false, encodingV2 = false;
let pending = {}, histories = {}, boards = {};

function hash(s) { let h = 2166136261; for (const c of String(s)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
function vector(tokens, dim) {
  const out = Array(dim).fill(0);
  for (const t of tokens) { const h = hash(t); out[h % dim] += h & 0x80000000 ? -1 : 1; }
  const scale = Math.sqrt(tokens.length || 1);
  return out.map(v => v / scale);
}
function flatten(x, prefix = '') {
  if (Array.isArray(x)) return x.flatMap((v, i) => flatten(v, `${prefix}.${i}`));
  if (x && typeof x === 'object') return Object.keys(x).sort().flatMap(k => flatten(x[k], `${prefix}.${k}`));
  return [`${prefix}=${x}`];
}
function alive(mon) { return mon && !mon.condition?.endsWith(' fnt') && mon.condition !== '0 fnt'; }
function permutations(items, n) { if (!n) return [[]]; return items.flatMap((v, i) => permutations(items.filter((_, j) => i !== j), n - 1).map(t => [v, ...t])); }
function enumerate(request, board) {
  const mons = request.side.pokemon;
  if (request.teamPreview) return permutations(mons.map((_, i) => i + 1), 4)
    .filter(p => p[2] < p[3]).map(p => `team ${p.join('')}`);
  const count = request.forceSwitch?.length || request.active?.length || 0;
  if (!count || request.wait) return [];
  const reserve = mons.map((p, i) => ({p, i: i + 1})).filter(x => !x.p.active && alive(x.p)).map(x => x.i);
  const requiredSwitches = request.forceSwitch?.filter((must, i) => must && !mons[i].reviving).length || 0;
  const slots = Array.from({length: count}, (_, i) => {
    if (request.forceSwitch) {
      if (!request.forceSwitch[i]) return ['pass'];
      if (mons[i].reviving) return mons.flatMap((mon, j) => !alive(mon) ? [`switch ${j + 1}`] : []);
      return [...reserve.map(j => `switch ${j}`), ...(reserve.length < requiredSwitches ? ['pass'] : [])];
    }
    const active = request.active[i];
    if (!active || !alive(mons[i]) || mons[i].commanding) return ['pass'];
    const options = active.trapped ? [] : reserve.map(j => `switch ${j}`);
    for (const [j, m] of active.moves.entries()) {
      if (m.disabled) continue;
      let targets = [0];
      const ally = alive(mons[i ^ 1]);
      if (['normal', 'any'].includes(m.target)) targets = [1, 2, ...(ally ? [-((i ^ 1) + 1)] : [])];
      else if (m.target === 'adjacentFoe') targets = [1, 2];
      else if (m.target === 'adjacentAlly') targets = [-((i ^ 1) + 1)];
      else if (m.target === 'adjacentAllyOrSelf') targets = [-i - 1, ...(ally ? [-((i ^ 1) + 1)] : [])];
      for (const target of targets) {
        const text = `move ${j + 1}` + (target ? ` ${target}` : '');
        options.push(text);
        if (active.canMegaEvo) options.push(text + ' mega');
      }
    }
    return options;
  });
  let choices = [''];
  for (const options of slots) choices = choices.flatMap(a => options.map(b => a ? `${a}, ${b}` : b));
  return choices.filter(c => {
    const switches = [...c.matchAll(/switch (\d+)/g)].map(m => m[1]);
    if (new Set(switches).size !== switches.length || (c.match(/ mega/g) || []).length > 1) return false;
    if (request.forceSwitch) {
      const revivals = request.forceSwitch.filter((must, i) => must && mons[i].reviving).length;
      if (switches.length !== revivals + Math.min(reserve.length, requiredSwitches)) return false;
    }
    return true;
  });
}
function actionTokens(choice, request) {
  if (choice.startsWith('team ')) return [...choice.slice(5)].flatMap((n, i) => flatten(request.side.pokemon[Number(n) - 1], `preview.${i}`));
  return choice.split(', ').flatMap((c, i) => {
    const t = c.split(' '), tokens = [`slot${i}.kind=${t[0]}`, `slot${i}.mega=${c.includes('mega')}`];
    if (t[0] === 'switch') return [...tokens, ...flatten(request.side.pokemon[Number(t[1]) - 1], `slot${i}.switch`)];
    if (t[0] === 'move') {
      const m = request.active[i].moves[Number(t[1]) - 1];
      const d = dex.moves.get(m.id || m.move);
      tokens.push(`slot${i}.target=${t[2] || 'auto'}`, `slot${i}.move=${d.id}`, `slot${i}.type=${d.type}`, `slot${i}.category=${d.category}`, `slot${i}.power=${Math.round(d.basePower / 20)}`, `slot${i}.priority=${d.priority}`);
    }
    return tokens;
  });
}
function observation(request, history, board) {
  return vector([...flatten(request, 'own'), ...flatten(board, 'public'), ...history.slice(-64).map((s, i) => `event.${Math.floor(i / 8)}=${s}`)], 512);
}
function baselineInfo(choice, request, board) {
  if (choice.startsWith('team ')) return {power: 0, heuristic: 0, friendlyDamage: 0, attacks: 0};
  const ownSide = request.side.id, foe = ownSide === 'p1' ? 'p2' : 'p1';
  let power = 0, heuristic = 0, friendlyDamage = 0, attacks = 0;
  for (const [i, c] of choice.split(', ').entries()) {
    const parts = c.split(' ');
    if (parts[0] !== 'move') continue;
    const m = request.active?.[i]?.moves[Number(parts[1]) - 1];
    if (!m) continue;
    const move = dex.moves.get(m.id || m.move);
    if (move.category === 'Status') { heuristic += ['tailwind','trickroom'].includes(move.id) && (board.turn || 0) <= 1 ? 12 : 0; continue; }
    attacks++;
    let bp = move.basePower || (move.damage ? 60 : 30);
    const target = Number(parts[2]) || 0;
    if (target < 0) { friendlyDamage++; power -= bp * 3; heuristic -= bp * 3; continue; }
    const own = dex.species.get(request.side.pokemon[i].details.split(',')[0]);
    let stab = own.types?.includes(move.type) ? 1.5 : 1;
    let stats = request.side.pokemon[i].stats || {};
    const attack = move.category === 'Physical' ? stats.atk : stats.spa;
    const targets = target > 0 ? [target] : ['allAdjacent','allAdjacentFoes'].includes(m.target) ? [1,2] : [];
    let multiplier = 0, count = 0;
    for (const t of targets) {
      const seen = board[foe + (t === 1 ? 'a' : 'b')];
      if (seen?.condition?.endsWith(' fnt')) continue;
      const species = seen ? dex.species.get(seen.details.split(',')[0]) : null;
      const effective = !species?.exists ? 1 : !dex.getImmunity(move.type, species.types) ? 0 : 2 ** dex.getEffectiveness(move.type, species.types);
      multiplier += effective; count++;
    }
    if (!targets.length) multiplier = 0.3;
    if (targets.length > 1 && count > 1) multiplier *= 0.75;
    power += bp * (targets.length > 1 ? Math.max(count,1) * 0.75 : 1);
    heuristic += bp * stab * (attack || 100) / 100 * multiplier * (typeof move.accuracy === 'number' ? move.accuracy / 100 : 1);
    if (c.includes(' mega')) { power += 0.1; heuristic += 0.1; }
  }
  return {power, heuristic, friendlyDamage, attacks};
}
function updateBoard(board, line) {
  const p = line.split('|'), kind = p[1], ident = p[2];
  if (kind === 'poke') board.preview.push(p.slice(2).join('|'));
  if (['switch', 'drag', 'replace'].includes(kind)) board[ident.slice(0, 3)] = {ident, details: p[3], condition: p[4]};
  if (['-damage', '-heal', '-sethp'].includes(kind) && board[ident?.slice(0, 3)]) board[ident.slice(0, 3)].condition = p[3];
  if (kind === 'faint' && board[ident?.slice(0, 3)]) board[ident.slice(0, 3)].condition = '0 fnt';
  if (kind === 'turn') board.turn = Number(ident);
  if (kind === '-weather') board.weather = ident;
  if (['-fieldstart', '-fieldend', '-sidestart', '-sideend', '-item', '-ability', 'move', '-mega', '-boost', '-unboost', '-status'].includes(kind)) {
    board.facts.push(line); if (board.facts.length > 128) board.facts.shift();
  }
}
async function consume(seat, channel, gen) {
  for await (const chunk of channel) {
    if (gen !== generation) return;
    for (const line of chunk.split('\n')) {
      if (line.startsWith('|request|')) {
        const request = JSON.parse(line.slice(9));
        if (request.wait) continue;
        const choices = enumerate(request, boards[seat]);
        if (!choices.length) throw new Error('No candidate orders');
        const id = ++serial;
        pending[seat] = {id, choices};
        emit({type: 'request', seat, id, turn: boards[seat].turn || 0,
          phase: request.teamPreview ? 'preview' : request.forceSwitch ? 'switch' : 'move',
          observation: [...observation(request, histories[seat], boards[seat]), ...(encodingV2 ? featuresV2.observation(request, boards[seat]) : [])],
          actions: choices.map(c => [...vector(actionTokens(c, request), 128), ...(encodingV2 ? featuresV2.action(c, request, boards[seat]) : [])]), choices,
          ...(baselineMetadata ? {baseline: choices.map(c => baselineInfo(c, request, boards[seat]))} : {}),
          ...(audit ? {evidence: {request, history: histories[seat], board: boards[seat]}} : {})});
      } else if (line.startsWith('|error|')) {
        if (line.includes('[Unavailable choice]')) {
          histories[seat].push(line);
          emit({type: 'choice_unavailable', seat, message: line});
        } else emit({type: 'battle_error', seat, message: line});
      } else {
        if (line.startsWith('|showteam|')) throw new Error('Unexpected team sheet reveal in CTS');
        if (/^\|(t:|player|uhtml|uhtmlchange|seed|debug)\|/.test(line)) continue;
        updateBoard(boards[seat], line);
        tactics.update(contexts[seat], line);corrected.update(contexts5[seat],line);trackers[seat].event(line,contexts5[seat]);
        histories[seat].push(line); if (histories[seat].length > 128) histories[seat].shift();
        if (seat === 'p1' && (line.startsWith('|win|') || line === '|tie')) {
          // Channel 1 contains only side-1 knowledge. Keep each side's own
          // filtered history separate when constructing next-game features.
          setMemory={p1:structuredClone(trackers.p1.constraints),p2:structuredClone(trackers.p2.constraints)};
          emit({type:'end',winner:line.startsWith('|win|')?line.slice(5):null,
            public_summary:{p1:ots.summary(contexts5.p1,'p2',gameActions.p1),
              p2:ots.summary(contexts5.p2,'p1',gameActions.p2)}});
        }
      }
    }
  }
}
class CurriculumStream extends BattleStream {
  pushMessage(type,data){
    const text=Array.isArray(data)?data.join('\n'):String(data);
    if(scenario&&!scenarioApplied&&type==='sideupdate'&&text.includes('|request|')){
      const raw=JSON.parse(text.split('|request|')[1]);
      if(!raw.teamPreview&&!raw.wait&&this.battle.turn===1){
        if(!this.scenarioQueued){this.scenarioQueued=true;queueMicrotask(()=>{
          scenarioApplied=true;const b=this.battle;
          for(const side of b.sides)for(const mon of side.active){
            const fraction=(side.id===scenario.seat?.slice(0,2)?scenario.own_hp:scenario.foe_hp)||.75;
            mon.sethp(Math.max(1,Math.floor(mon.maxhp*fraction)));
            b.add('-damage',mon,mon.getHealth);
            if(scenario.theme==='switch_pressure'&&side.id===scenario.seat&&mon.species.baseSpecies==='Gholdengo')b.boost({spa:-2},mon,mon);
          }
          b.sendUpdates();b.makeRequest('move');for(const side of b.sides)side.emitRequest();b.sentRequests=true;
        });}
        return;
      }
    }
    super.pushMessage(type,data);
  }
}
async function start(msg) {
  baselineSeats=msg.baseline_seats||['p1','p2'];
  exposeAudit = !!msg.audit;
  audit = true;
  baselineMetadata = true;
  encodingV2 = true;
  generation++;
  if (stream) await stream.writeEnd();
  const gen = generation;
  pending = {}; histories = {p1: [], p2: []};
  boards = {p1: {preview: [], facts: []}, p2: {preview: [], facts: []}};
  contexts = {p1:tactics.initial(),p2:tactics.initial()};
  contexts5={p1:corrected.initial(),p2:corrected.initial()};trackers={p1:new beliefTools.Tracker(),p2:new beliefTools.Tracker()};
  publicSheets={p1:ots.sheet(Teams.unpack(msg.teams[1])),p2:ots.sheet(Teams.unpack(msg.teams[0]))};
  match=msg.match||{game:1,score:{p1:0,p2:0},history:[]};
  if(msg.new_set!==false)setMemory={};
  for(const seat of ['p1','p2'])trackers[seat].constraints=structuredClone(setMemory[seat]||{});
  gameActions={p1:[],p2:[]};
  scenario=msg.scenario||null;scenarioApplied=false;
  stream = new CurriculumStream(); channels = getPlayerStreams(stream);
  consume('p1', channels.p1, gen).catch(e => emit({type: 'fatal', message: e.stack}));
  consume('p2', channels.p2, gen).catch(e => emit({type: 'fatal', message: e.stack}));
  // Drain unused channels; never feed their content into the policy.
  for (const k of ['omniscient', 'spectator', 'p3', 'p4']) (async () => { for await (const _ of channels[k]) {} })().catch(() => {});
  const validator = new TeamValidator(FORMAT);
  for (const team of msg.teams) { const problems = validator.validateTeam(Teams.unpack(team)); if (problems) throw new Error(problems.join('; ')); }
  await channels.omniscient.write(`>start ${JSON.stringify({formatid: FORMAT, seed: msg.seed})}\n>player p1 ${JSON.stringify({name: 'Learner1', team: msg.teams[0]})}\n>player p2 ${JSON.stringify({name: 'Learner2', team: msg.teams[1]})}`);
}
function corpus(count, seed) {
  const validator = new TeamValidator(FORMAT), teams = [], seen = new Set();
  const items = ['Sitrus Berry', 'Leftovers', 'Life Orb', 'Focus Sash', 'Clear Amulet', 'Covert Cloak', 'Lum Berry', 'Mental Herb', 'White Herb', 'Safety Goggles'];
  for (let attempt = 0; teams.length < count && attempt < count * 100; attempt++) {
    const t = Teams.generate('gen9championsrandomdoublesbattle', {seed: [seed, attempt + 1, 19, 23]});
    const used = new Set();
    for (const mon of t) {
      mon.level = 50;
      if (used.has(mon.item)) mon.item = items.find(item => !used.has(item)) || '';
      used.add(mon.item);
    }
    if (validator.validateTeam(t)) continue;
    const family = t.map(m => m.species).sort().join('|');
    if (seen.has(family)) continue;
    seen.add(family); teams.push({family, packed: Teams.pack(t), export: Teams.export(t, {useStatPoints: true})});
  }
  if (teams.length < count) throw new Error(`Only generated ${teams.length}/${count} legal teams`);
  return teams;
}
if (require.main === module) {
  const rl = readline.createInterface({input: process.stdin});
  let queue = Promise.resolve();
  rl.on('line', line => { queue = queue.then(async () => {
    const msg = JSON.parse(line);
    if (msg.type === 'corpus') emit({type: 'corpus', teams: corpus(msg.count, msg.seed)});
    else if (msg.type === 'start') await start(msg);
    else if (msg.type === 'choose') {
      const p = pending[msg.seat];
      if (!p || p.id !== msg.id || !Number.isInteger(msg.index) || !p.choices[msg.index]) throw new Error('Stale or invalid order');
      gameActions[msg.seat].push({phase:p.choices[msg.index].startsWith('team ')?'preview':'battle',choice:p.choices[msg.index]});
      delete pending[msg.seat];
      await channels[msg.seat].write(p.choices[msg.index]);
    } else if (msg.type === 'quit') { if (stream) await stream.writeEnd(); process.exit(0); }
    else throw new Error('Unknown bridge message');
  }).catch(e => emit({type: 'fatal', message: e.stack})); });
  rl.on('close', () => process.exit(0));
  emit({type: 'ready', format: FORMAT, mod: dex.currentMod});
}
module.exports = {enumerate, observation, actionTokens, updateBoard, corpus, vector, baselineInfo};
