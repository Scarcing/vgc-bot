/* Bounded Showdown challenge transport. Authentication values never enter logs. */
'use strict';
const readline = require('readline');
const {enumerate, observation, actionTokens, updateBoard, vector, baselineInfo} = require('./showdown_bridge.cjs');
const {Dex} = require('../vendor/pokemon-showdown/dist/sim');
const structuredFeatures = require('./features_v2.cjs')(Dex.mod('champions'));
const tactics=require('./tactics_v3.cjs')(Dex.mod('champions'));
const FORMAT = 'gen9championsvgc2026regmc';
const emit = x => process.stdout.write(JSON.stringify(x) + '\n');
const toID = x => String(x).toLowerCase().replace(/[^a-z0-9]/g, '');
let socket, username, target, active = null, pending = null, counter = 0, requestSerial = 0, encodingV2 = false, challengeLimit = 3;
const rooms = new Map();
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
  const encoded=encodeSnapshot(request,state.history,state.board,true),choices=encoded.choices;
  const extra=tactics.encode(request,state.board,state.context,choices);
  encoded.observation.push(...extra.observation);encoded.actions.forEach((a,i)=>a.push(...extra.actions[i]));
  encoded.action_classes=extra.action_classes;encoded.tactical=extra.tactical;encoded.potential=extra.potential;
  if (!choices.length) throw new Error('No candidate orders for live request');
  state.pending = {id:++requestSerial, choices, rqid:raw.rqid};
  emit({type:'request',room:state.room,seat,id:state.pending.id,phase:request.teamPreview?'preview':request.forceSwitch?'switch':'move',
        turn:state.board.turn||0, ...encoded,
        baseline:choices.map(c=>baselineInfo(c,request,state.board))});
}
function checkRoom(state) {
  if (state.verified || !state.players.p1 || !state.players.p2) return;
  const ids=Object.values(state.players).map(toID);
  if (!pending || !ids.includes(toID(username)) || !ids.includes(toID(target))) return;
  if (!state.room.startsWith(`battle-${FORMAT}-`) || active) throw new Error('Unexpected format or concurrent live battle');
  state.verified=true; active=state.room; pending=null;
  state.seat=toID(state.players.p1)===toID(username)?'p1':'p2';
  send('/rejectopenteamsheets',state.room);send('/timer on',state.room);
  emit({type:'battle_started',room:state.room,seat:state.seat,players:state.players});
}
function battleMessage(room, lines) {
  let state=rooms.get(room);
  if (!state) {
    if (!pending || !room.startsWith(`battle-${FORMAT}-`)) return;
    state={room,players:{},history:[],board:{preview:[],facts:[]},context:tactics.initial(),verified:false,finished:false}; rooms.set(room,state);
  }
  for (const line of lines) {
    if (line.startsWith('|player|')) {const p=line.split('|'); state.players[p[2]]=p[3];}
  }
  checkRoom(state);
  for(const line of lines)if(state.verified&&line.startsWith('|raw|')&&/rating|ladder/i.test(line))emit({type:'rating_update',room,message:line.slice(0,1200)});
  if (!state.verified || state.finished) return;
  for (const line of lines) {
    if (line.startsWith('|request|')) {
      const raw=JSON.parse(line.slice(9));
      if (raw.side && raw.side.id!==state.seat) throw new Error('Wrong player request channel');
      snapshot(state,raw); continue;
    }
    if (line.startsWith('|showteam|')) throw new Error('Unexpected open team sheet reveal');
    if (line.startsWith('|error|')) {
      emit({type:line.includes('[Unavailable choice]')?'choice_unavailable':'battle_error',room,message:line});
      continue;
    }
    if (/^\|(t:|player|uhtml|uhtmlchange|seed|debug|init|title|j|J|l|L|c|c:|html|raw|inactive|inactiveoff)\|/.test(line)) continue;
    updateBoard(state.board,line);tactics.update(state.context,line);
    state.history.push(line); if(state.history.length>128) state.history.shift();
    if (line.startsWith('|')) emit({type:'battle_event',room,line});
    if (line.startsWith('|win|')||line==='|tie') {
      state.finished=true; active=null;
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
  encodingV2=msg.encoding==='structured-v2';
  challengeLimit=msg.challengeLimit ?? 3;
  if(!Number.isInteger(challengeLimit)||challengeLimit<1||challengeLimit>9) throw new Error('Invalid bounded challenge allowance');
  if(msg.mode!=='direct-challenge'||toID(target)!=='mikumiku37')throw new Error('Only direct challenges to mikumiku37 are authorized by this adapter');
  socket=new WebSocket('wss://sim3.psim.us/showdown/websocket');
  socket.addEventListener('open',()=>emit({type:'connected'}));
  socket.addEventListener('error',()=>emit({type:'fatal',message:'Showdown websocket connection failed'}));
  socket.addEventListener('close',()=>emit({type:'disconnected'}));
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
      else if(msg.type==='challenge') {
        if(active||pending||counter>=challengeLimit) throw new Error('Challenge/session concurrency limit reached');
        counter++; pending={started:Date.now()};
        send(`/utm ${msg.team}`);send(`/challenge ${target}, ${FORMAT}`);
        emit({type:'challenge_sent',attempt:counter});
      } else if(msg.type==='cancel') {send(`/cancelchallenge ${target}`);pending=null;}
      else if(msg.type==='choose') {
        const state=rooms.get(msg.room), p=state?.pending;
        if(msg.room!==active||!p||p.id!==msg.id||!p.choices[msg.index]) throw new Error('Stale live choice');
        send(`/choose ${p.choices[msg.index]}`+(p.rqid!==undefined?`|${p.rqid}`:''),msg.room); state.pending=null;
      } else if(msg.type==='forfeit') {if(active) send('/forfeit',active);}
      else if(msg.type==='quit') {if(socket) socket.close(); setTimeout(()=>process.exit(0),200);}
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
