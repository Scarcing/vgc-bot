'use strict';
// Persistent incoming-challenge transport; policy inference is handled by Python.
const fs=require('node:fs'),readline=require('node:readline'),{randomInt}=require('node:crypto');
const features=require('./live_stage5_features.cjs');
const {TeamValidator,Teams}=require('../vendor/pokemon-showdown/dist/sim');
const FORMAT='gen9championsvgc2026regmc';
const toID=x=>String(x||'').toLowerCase().replace(/[^a-z0-9]/g,'');
const normalizeRequest=(raw,seat)=>{const r=structuredClone(raw);delete r.rqid;if(!r.forceSwitch)delete r.noCancel;if(r.side)r.side.name=seat==='p1'?'Learner1':'Learner2';return r;};
const emit=x=>process.stdout.write(JSON.stringify(x)+'\n');
class ChallengeServer {
  constructor(send,output,teams,username='tinkatool') {
    this.send=send;this.output=output;this.teams=teams;this.username=username;this.queue=new Map();this.rooms=new Map();this.pending=null;this.active=null;this.serial=0;this.loggedIn=false;
  }
  challenges(data) {
    this.queue=new Map(Object.entries(data.challengesFrom||{}).filter(([user,format])=>toID(user)!==toID(this.username)&&format===FORMAT));
    this.pump();
  }
  privateMessage(line) {
    const [, ,from,to,...body]=line.split('|');
    if(toID(to)!==toID(this.username)||toID(from)===toID(this.username))return;
    const message=body.join('|'),user=toID(from);
    if(message==='/challenge'){this.queue.delete(user);return;}
    if(!message.startsWith('/challenge '))return;
    const format=message.slice(11).split('|')[0];
    if(format===FORMAT){this.queue.set(user,format);this.pump();}
  }
  pump() {
    if(!this.loggedIn||this.pending||this.active||!this.queue.size)return;
    const user=this.queue.keys().next().value,team=this.teams[randomInt(this.teams.length)];
    this.queue.delete(user);this.pending={user,team:team.id,at:Date.now()};
    this.send('/utm '+team.packed);this.send('/accept '+user);
    this.output({type:'accepting',team:team.id,queued:this.queue.size});
  }
  battle(room,lines) {
    if(!room.startsWith('battle-'+FORMAT+'-'))return;
    let s=this.rooms.get(room);
    if(!s){s={view:features.createView(),players:{},pending:null,finished:false};this.rooms.set(room,s);}
    for(const line of lines)if(line.startsWith('|player|')){const p=line.split('|');s.players[p[2]]=p[3];}
    if(!s.seat){
      const own=Object.keys(s.players).find(seat=>toID(s.players[seat])===toID(this.username));
      if(!own||!s.players.p1||!s.players.p2)return;
      if(this.active&&this.active!==room)throw Error('Unexpected concurrent battle');
      s.seat=own;this.active=room;this.pending=null;
      this.send('/rejectopenteamsheets',room);this.send('/timer on',room);
      this.output({type:'battle_started',room});
    }
    if(s.finished)return;
    for(const line of lines){
      if(line.startsWith('|request|')){
        const raw=JSON.parse(line.slice(9));if(raw.wait)continue;
        if(raw.side?.id!==s.seat)throw Error('Wrong player channel');
        const encoded=features.encode(s.view,normalizeRequest(raw,s.seat));
        if(!encoded.choices.length)throw Error('No legal candidate choices');
        s.pending={id:++this.serial,rqid:raw.rqid,choices:encoded.choices};
        this.output({type:'request',room,id:s.pending.id,observation:encoded.observation,actions:encoded.actions,action_classes:encoded.action_classes});
      }else if(line.startsWith('|error|')){
        if(line.includes('[Unavailable choice]'))s.view.history.push(line);
        this.output({type:'battle_error',message:line.slice(0,500)});
      }else if(line.startsWith('|showteam|')){
        // This policy is CTS: never incorporate the opponent's private sheet.
        continue;
      }else if(!/^\|(t:|player|uhtml|uhtmlchange|seed|debug|init|title|j|J|l|L|c|c:|html|raw|inactive|inactiveoff|sentchoice)\|/.test(line)){
        features.update(s.view,line);
        if(line.startsWith('|win|')||line==='|tie'){
          s.finished=true;this.active=null;this.send('/leave',room);this.rooms.delete(room);
          this.output({type:'end',room});setTimeout(()=>this.pump(),1000).unref();
        }
      }
    }
  }
  choose(msg) {
    const s=this.rooms.get(msg.room),p=s?.pending;
    if(this.active!==msg.room||!p||p.id!==msg.id)return; // stale inference after a newer request
    if(!p.choices[msg.index])throw Error('Invalid policy action');
    this.send('/choose '+p.choices[msg.index]+(p.rqid!==undefined?'|'+p.rqid:''),msg.room);s.pending=null;
  }
}
async function main(){
  const bundle=JSON.parse(fs.readFileSync(process.env.TINKATOOL_BUNDLE||'artifacts/serving-stage5/manifest.json'));
  const teams=JSON.parse(fs.readFileSync(bundle.teams));
  if(!teams.length)throw Error('Empty training pool');
  for(const team of teams){const problems=new TeamValidator(FORMAT).validateTeam(Teams.unpack(team.packed));if(problems)throw Error('Training team invalid: '+team.id);}
  let socket,loginTimer,lastMessage=Date.now();
  const send=(command,room='')=>socket.send(room+'|'+command);
  const server=new ChallengeServer(send,emit,teams,process.env.SHOWDOWN_USERNAME||'tinkatool');
  const fail=reason=>{emit({type:'fatal',message:reason});process.exit(1);};
  socket=new WebSocket('wss://sim3.psim.us/showdown/websocket');
  loginTimer=setTimeout(()=>fail('Showdown login timed out'),60000);
  socket.addEventListener('close',()=>fail('Showdown disconnected'));
  socket.addEventListener('error',()=>fail('Showdown connection failed'));
  socket.addEventListener('message',async event=>{
    lastMessage=Date.now();
    try{
      const lines=String(event.data).split('\n');
      if(lines[0].startsWith('>battle-'))return server.battle(lines.shift().slice(1),lines);
      for(const line of lines){
        if(line.startsWith('|challstr|')){
          const password=process.env.SHOWDOWN_PASSWORD;if(!password)throw Error('Runtime password missing');
          const response=await fetch('https://play.pokemonshowdown.com/api/login',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({name:server.username,pass:password,challstr:line.slice(10)}),signal:AbortSignal.timeout(20000)});
          if(!response.ok)throw Error('Showdown login HTTP '+response.status);
          const data=JSON.parse((await response.text()).replace(/^\]/,''));
          if(!data.assertion||data.assertion.startsWith(';'))throw Error('Showdown rejected login');
          delete process.env.SHOWDOWN_PASSWORD;send('/trn '+server.username+',0,'+data.assertion);
        }else if(line.startsWith('|updateuser|')){
          const p=line.split('|');if(toID(p[2])===toID(server.username)&&p[3]==='1'){
            clearTimeout(loginTimer);server.loggedIn=true;emit({type:'logged_in',username:server.username,teams:teams.length});send('/cmd userdetails '+server.username);server.pump();
          }
        }else if(line.startsWith('|updatechallenges|'))server.challenges(JSON.parse(line.slice(18)));
        else if(line.startsWith('|pm|'))server.privateMessage(line);
        else if(line.startsWith('|queryresponse|userdetails|')){
          const data=JSON.parse(line.slice('|queryresponse|userdetails|'.length));
          if(toID(data.userid||data.id)===toID(server.username))emit({type:'account_state',group:data.group});
        }
        else if(line.startsWith('|updatesearch|')){
          const data=JSON.parse(line.slice(14));
          for(const room of Object.keys(data.games||{}))if(room.startsWith('battle-'+FORMAT+'-')&&!server.rooms.has(room))send('/join '+room);
        }else if(line.startsWith('|nametaken|'))throw Error('Showdown account login failed');
        else if(line.startsWith('|popup|'))emit({type:'notice',message:line.slice(0,500)});
      }
    }catch(error){fail(error.message);}
  });
  setInterval(()=>{
    if(Date.now()-lastMessage>180000)fail('Showdown connection heartbeat timed out');
    if(server.pending&&Date.now()-server.pending.at>45000){server.pending=null;server.pump();}
    if(server.loggedIn)send('/cmd userdetails '+server.username);
  },30000).unref();
  readline.createInterface({input:process.stdin}).on('line',line=>{try{server.choose(JSON.parse(line));}catch(error){fail(error.message);}}).on('close',()=>process.exit(0));
}
if(require.main===module)main().catch(error=>{emit({type:'fatal',message:error.message});process.exit(1);});
module.exports={ChallengeServer,normalizeRequest,FORMAT};
