/* Bounded Showdown challenge transport. Authentication values never enter logs. */
'use strict';
const readline = require('readline'),fs=require('fs'),path=require('path');
const {enumerate, observation, actionTokens, updateBoard, vector, baselineInfo} = require('./showdown_bridge.cjs');
const {Dex} = require('../vendor/pokemon-showdown/dist/sim');
const structuredFeatures = require('./features_v2.cjs')(Dex.mod('champions'));
const tactics=require('./tactics_v3.cjs')(Dex.mod('champions'));
const features4=require('./features_v4.cjs')(Dex.mod('champions'));
const corrected=require('./tactics_v5.cjs')(Dex.mod('champions'));
const mechanics=require('./mechanics_v5.cjs')(Dex.mod('champions'));
const priors=JSON.parse(fs.readFileSync(path.join(__dirname,'../data/usage/2026-09/priors.json'),'utf8'));
const beliefTools=require('./beliefs_v5.cjs')(Dex.mod('champions'),priors);
const FORMAT = 'gen9championsvgc2026regmc';
const emit = x => process.stdout.write(JSON.stringify(x) + '\n');
const toID = x => String(x).toLowerCase().replace(/[^a-z0-9]/g, '');
let socket, username, target, active = null, pending = null, counter = 0, requestSerial = 0, encodingV2 = false, challengeLimit = 100000, deadlineMs=0, deadlineTimer;
const rooms = new Map();
let stage5Features;
let accountActivity = null, cancelling = false, recoverConnections = false;
const send = (command, room='') => socket.send(room + '|' + command);

function normalizeRequest(raw, seat) {
  const request = structuredClone(raw);
  delete request.rqid;
  // The local simulator includes noCancel on forced replacements. Keep that
  // mechanic-phase field, while excluding the transport-only normal-turn flag.
  if(!request.forceSwitch)delete request.noCancel;
  if (request.side) request.side.name = seat === 'p1' ? 'Learner1' : 'Learner2';
  return request;
}
function encodeSnapshot(request,history,board,structured=false) {
  const choices=enumerate(request,board);
  return {choices,
    observation:[...observation(request,history,board),...(structured?structuredFeatures.observation(request,board):[])],
    actions:choices.map(c=>[...vector(actionTokens(c,request),128),...(structured?structuredFeatures.action(c,request,board):[])])};
}
function snapshot(state, raw) {
  const seat = raw.side?.id || state.seat;
  if (!seat || raw.wait) return;
  state.seat = seat;
  const request = normalizeRequest(raw, seat);
  const encoded = state.stage5 ? stage5Features.encode(state.stage5, request) : encodeStage4(state, request);
  const choices = encoded.choices;
  if (!choices.length) throw new Error('No candidate orders for live request');
  if(state.pending?.choiceTimer)clearTimeout(state.pending.choiceTimer);
  state.pending = {id:++requestSerial, choices, rqid:raw.rqid, receivedAt:Date.now(), delayMs:5000+Math.random()*10000};
  emit({type:'request',room:state.room,seat,id:state.pending.id,phase:request.teamPreview?'preview':request.forceSwitch?'switch':'move',
        turn:encoded.evidence.board.turn||0, ...encoded});
}
function encodeStage4(state, request) {
  const encoded=encodeSnapshot(request,state.history,state.board,true),choices=encoded.choices;
  const extra=tactics.encode(request,state.board,state.context,choices);
  encoded.observation.push(...extra.observation);encoded.actions.forEach((a,i)=>a.push(...extra.actions[i]));
  const v4=features4.encode(request,state.board,state.context,choices);
  encoded.observation.push(...v4.observation);encoded.actions.forEach((a,i)=>a.push(...v4.actions[i]));
  encoded.action_classes=extra.action_classes;encoded.tactical=extra.tactical;encoded.potential=extra.potential;
  state.beliefContext.weatherSuppressed=Object.values(state.beliefContext.slots).some(m=>['airlock','cloudnine'].includes(m.ability));
  const beliefs=state.tracker.snapshot(request,state.beliefContext);
  const correctedActions=corrected.encode(request,state.board,state.beliefContext,choices);
  const entities=corrected.build(request,state.board,state.beliefContext).ownEntities;
  const audit=(request.active||[]).flatMap((slot,i)=>(slot?.moves||[]).map(m=>{const move=mechanics.resolve(Dex.mod('champions').moves.get(m.id||m.move),entities[i],state.beliefContext);return {slot:i,move:move.id,type:move.type,power:move.basePower,conversion:move.conversion,unresolved:move.unresolvedTypeCallback};}));
  encoded.tactical_corrected=correctedActions.tactical;encoded.beliefs=beliefs;encoded.mechanics_audit=audit;
  encoded.evidence={request,history:state.history,board:state.board};
  encoded.baseline=choices.map(c=>baselineInfo(c,request,state.board));
  return encoded;
}
function checkRoom(state) {
  if (state.verified || !state.players.p1 || !state.players.p2) return;
  const ids=Object.values(state.players).map(toID);
  if (!pending || !ids.includes(toID(username))) return;
  if(pending.mode==='challenge'&&!ids.includes(toID(target)))throw new Error('Unexpected challenge opponent');
  if(ids.filter(x=>x!==toID(username)).length!==1)throw new Error('Unexpected players');
  if (!state.room.startsWith(`battle-${FORMAT}-`) || active) throw new Error('Unexpected format or concurrent live battle');
  state.verified=true; active=state.room; pending=null;
  state.seat=toID(state.players.p1)===toID(username)?'p1':'p2';
  send('/rejectopenteamsheets',state.room);
  state.timerTask=setTimeout(()=>{
    if(active===state.room&&!state.finished&&!state.timerOn&&Date.now()<deadlineMs){
      send('/timer on',state.room);emit({type:'timer_requested',room:state.room,at:Date.now()/1000});
    }
  },3000);
  emit({type:'battle_started',room:state.room,seat:state.seat,players:state.players});
}
function battleMessage(room, lines) {
  let state=rooms.get(room);
  if (!state) {
    if (!pending || !room.startsWith(`battle-${FORMAT}-`)) return;
    state={room,players:{},history:[],board:{preview:[],facts:[]},context:tactics.initial(),beliefContext:corrected.initial(),tracker:new beliefTools.Tracker(),verified:false,finished:false}; rooms.set(room,state);
    if (stage5Features) state.stage5 = stage5Features.createView();
  }
  for (const line of lines) {
    if (line.startsWith('|player|')) {const p=line.split('|'); state.players[p[2]]=p[3];}
  }
  checkRoom(state);
  for(const line of lines)if(state.verified&&line.startsWith('|raw|')&&/rating|ladder/i.test(line))emit({type:'rating_update',room,message:line.slice(0,1200)});
  if (!state.verified || state.finished) return;
  for (const line of lines) {
    if(line.startsWith('|inactiveoff|'))state.timerOn=false;
    else if(line.startsWith('|inactive|')&&/timer is ON|Time left:|seconds left|has .* seconds/i.test(line))state.timerOn=true;
    if (line.startsWith('|request|')) {
      const raw=JSON.parse(line.slice(9));
      if (raw.side && raw.side.id!==state.seat) throw new Error('Wrong player request channel');
      snapshot(state,raw); continue;
    }
    if (line.startsWith('|showteam|')) throw new Error('Unexpected open team sheet reveal');
    if (line.startsWith('|error|')) {
      if (state.stage5 && line.includes('[Unavailable choice]')) state.stage5.history.push(line);
      emit({type:line.includes('[Unavailable choice]')?'choice_unavailable':'battle_error',room,message:line});
      continue;
    }
    if (/^\|(t:|player|uhtml|uhtmlchange|seed|debug|init|title|j|J|l|L|c|c:|html|raw|inactive|inactiveoff)\|/.test(line)) continue;
    if (state.stage5) {
      if (!line.startsWith('|sentchoice|')) stage5Features.update(state.stage5, line);
    } else {
      updateBoard(state.board,line);tactics.update(state.context,line);corrected.update(state.beliefContext,line);state.tracker.event(line,state.beliefContext);
      state.history.push(line); if(state.history.length>128) state.history.shift();
    }
    if (line.startsWith('|')) emit({type:'battle_event',room,line});
    if (line.startsWith('|win|')||line==='|tie') {
      state.finished=true; active=null;clearTimeout(state.timerTask);
      if(state.pending?.choiceTimer)clearTimeout(state.pending.choiceTimer);state.pending=null;
      send('/leave',room);
      emit({type:'end',room,winner:line.startsWith('|win|')?line.slice(5):null});
    }
  }
}
async function authenticate(challstr) {
  const password=process.env.SHOWDOWN_PASSWORD;
  if (!password) throw new Error('Runtime password missing');
  const response=await fetch('https://play.pokemonshowdown.com/api/login',{
    method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},
    body:new URLSearchParams({name:username,pass:password,challstr}),signal:AbortSignal.timeout(20000)});
  const text=await response.text();
  if (!response.ok) throw new Error(`Login HTTP ${response.status}`);
  let data;
  try {data=JSON.parse(text.replace(/^\]/,''));} catch {throw new Error('Login response was not valid JSON');}
  if (!data.assertion || data.assertion.startsWith(';;') || data.assertion.startsWith(';')) throw new Error('Login failed; check runtime credentials');
  delete process.env.SHOWDOWN_PASSWORD;
  send(`/trn ${username},0,${data.assertion}`);
}
function globalMessage(lines) {
  for (const line of lines) {
    if (line.startsWith('|challstr|')) authenticate(line.slice(10)).catch(e=>emit({type:'fatal',message:e.message}));
    else if (line.startsWith('|updateuser|')) {
      const p=line.split('|'); if(toID(p[2])===toID(username)&&p[3]==='1') emit({type:'logged_in',username});
    } else if (line.startsWith('|updatesearch|')) {
      const data = JSON.parse(line.slice('|updatesearch|'.length));
      accountActivity = {type:'account_activity', searching:data.searching, games:Object.keys(data.games || {})};
      if (cancelling && !accountActivity.searching?.length && !accountActivity.games.length) {
        pending = null;
        cancelling = false;
      }
      emit(accountActivity);
    } else if (line.startsWith('|updatechallenges|')) emit({type:'challenge_update',data:JSON.parse(line.slice(18))});
    else if (line.startsWith('|queryresponse|userdetails|')) {
      const data=JSON.parse(line.split('|').slice(3).join('|'));
      if(toID(data.userid||data.id)===toID(username)) emit({type:'account_state',group:data.group,userid:data.userid||data.id});
    }
    else if (line.startsWith('|popup|')||line.startsWith('|nametaken|')) {
      const blocked=/\bproxy\b|\bIP\b.*\b(?:locked|banned)\b/i.test(line);
      emit({type:blocked?'service_blocked':'notice',message:line.slice(0,500)});
    }
    else if (line.startsWith('|pm|')) {
      const p=line.split('|'); if(toID(p[2])===toID(target)) emit({type:'opponent_notice',message:p.slice(4).join('|').slice(0,500)});
    }
  }
}
function connect(msg) {
  username=msg.username; target=msg.opponent;
  deadlineMs=msg.deadlineUnix*1000;
  if(!Number.isFinite(deadlineMs)||deadlineMs<=Date.now()||deadlineMs-Date.now()>12*3600000)throw new Error('Invalid absolute live deadline');
  deadlineTimer=setTimeout(()=>{
    if(pending){send(`/cancelsearch ${FORMAT}`);pending=null;}
    if(active)send('/forfeit',active);
    emit({type:'deadline_reached'});socket.close();setTimeout(()=>process.exit(0),500);
  },deadlineMs-Date.now());
  encodingV2=msg.encoding==='structured-v2';
  recoverConnections = Boolean(msg.recoverConnections);
  stage5Features = msg.policyStage === 5 ? require('./live_stage5_features.cjs') : undefined;
  challengeLimit=msg.challengeLimit ?? 3;
  if(!Number.isInteger(challengeLimit)||challengeLimit<1||challengeLimit>100000) throw new Error('Invalid bounded request allowance');
  if(msg.mode!=='stage5-ladder-window'||target)throw new Error('Invalid live session mode/target');
  socket=new WebSocket('wss://sim3.psim.us/showdown/websocket');
  socket.addEventListener('open',()=>emit({type:'connected'}));
  socket.addEventListener('error',()=>emit({type:'socket_error',message:'Showdown WebSocket reported an error'}));
  socket.addEventListener('close',event=>emit({type:'disconnected',code:event.code,reason:event.reason,clean:event.wasClean}));
  socket.addEventListener('message',e=>{
    try {
      const lines=String(e.data).split('\n');
      if(lines[0].startsWith('>battle-')) battleMessage(lines.shift().slice(1),lines);
      else globalMessage(lines);
    } catch(e) {emit({type:'fatal',message:e.message});}
  });
}
function handleCommand(msg) {
      if(msg.type==='connect') connect(msg);
      else if(msg.type==='query_account') send(`/cmd userdetails ${username}`);
      else if(msg.type==='query_activity') send('/cancelsearch');
      else if(msg.type==='validate_team') {const {TeamValidator,Teams}=require('../vendor/pokemon-showdown/dist/sim');const problems=new TeamValidator(FORMAT).validateTeam(Teams.unpack(msg.team));if(problems)throw Error('Illegal team: '+problems.join('; '));emit({type:'team_validated'});}
      else if(msg.type==='search') {
        if(Date.now()>=deadlineMs)throw new Error('Live deadline reached');
        if(active||pending||counter>=challengeLimit)throw new Error('Single-game/session limit reached');
        if (recoverConnections && (!accountActivity || accountActivity.games.length || accountActivity.searching?.length !== 0)) {
          throw new Error('Showdown has not confirmed that matchmaking is clear');
        }
        counter++;pending={started:Date.now(),mode:msg.type};
        send(`/utm ${msg.team}`);
        send(`/search ${FORMAT}`);
        emit({type:msg.type+'_sent',attempt:counter});
      } else if(msg.type==='cancel') {
        if (msg.confirmed) {
          cancelling = true;
          send('/cancelsearch');
          return;
        }
        if(pending?.mode==='challenge')send(`/cancelchallenge ${target}`);
        if(pending?.mode==='search')send(`/cancelsearch ${FORMAT}`);
        pending=null;emit({type:'cancel_sent'});
      }
      else if(msg.type==='choose') {
        const state=rooms.get(msg.room), p=state?.pending;
        if(msg.room!==active||!p||p.id!==msg.id||!p.choices[msg.index]) throw new Error('Stale live choice');
        if(p.choiceTimer)throw new Error('Choice already scheduled');
        const sendAt=p.receivedAt+p.delayMs;
        p.choiceTimer=setTimeout(()=>{
          if(active!==msg.room||state.pending!==p||state.finished||Date.now()>=deadlineMs)return;
          send(`/choose ${p.choices[msg.index]}`+(p.rqid!==undefined?`|${p.rqid}`:''),msg.room);state.pending=null;
          emit({type:'choice_sent',room:msg.room,id:p.id,wait_seconds:(Date.now()-p.receivedAt)/1000,choice:p.choices[msg.index]});
        },Math.max(0,sendAt-Date.now()));
        emit({type:'choice_scheduled',room:msg.room,id:p.id,delay_seconds:p.delayMs/1000});
      } else if(msg.type==='forfeit') {if(active) send('/forfeit',active);}
      else if(msg.type==='quit') {clearTimeout(deadlineTimer);if(socket) socket.close(); setTimeout(()=>process.exit(0),200);}
      else throw new Error('Unsupported live command');
}
if(require.main===module) {
  readline.createInterface({input:process.stdin}).on('line',line=>{
    try {handleCommand(JSON.parse(line));}
    catch(e) {emit({type:'fatal',message:e.message});}
  });
  emit({type:'ready',format:FORMAT});
}
module.exports={normalizeRequest,handleCommand,encodeSnapshot};
