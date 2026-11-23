"""Create isolated OTS adapters without changing historical encoder sources."""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def replace_once(source,old,new):
    if source.count(old)!=1:raise RuntimeError(f'Expected one adapter insertion: {old[:90]}')
    return source.replace(old,new,1)

def main():
    src=(ROOT/'tools/features_v5.cjs').read_text()
    src=replace_once(src,"const known=record?.[1],slot=", "const known=record?.[1]||(ctx.sheet?.[s.baseSpecies]?{...ctx.sheet[s.baseSpecies],details:s.name,condition:'100/100'}:null),slot=")
    (ROOT/'tools/features_v6.cjs').write_text(src,encoding='utf-8')
    src=(ROOT/'tools/stage5_bridge.cjs').read_text()
    src=replace_once(src,"typed5=require('./features_v5.cjs')", "typed5=require('./features_v6.cjs')")
    src=replace_once(src,"let contexts5={}", "const ots=require('./ots_v6.cjs')(dex);\nlet publicSheets={},match={},setMemory={},gameActions={};\nlet contexts5={}")
    src=replace_once(src,"    const beliefs=trackers[message.seat].snapshot(request,ctx)",
        "    ots.apply(ctx,request,publicSheets[message.seat]);\n    const beliefs=trackers[message.seat].snapshot(request,ctx)")
    src=replace_once(src,"beliefTools.posterior(species.name,{},ctx,enemy,[])",
        "beliefTools.posterior(species.name,{...ots.find(publicSheets[message.seat],species.name),itemKnown:true},ctx,enemy,Object.values(trackers[message.seat].constraints).flat())")
    src=replace_once(src,"    message.actions=message.choices.map", "    message.observation.push(...ots.extras(request,board,publicSheets[message.seat],match,vector,flatten));\n    message.actions=message.choices.map")
    src=replace_once(src,"message.observation.length!==3241", "message.observation.length!==3945")
    src=replace_once(src,"if (seat === 'p1' && (line.startsWith('|win|') || line === '|tie')) emit({type: 'end', winner: line.startsWith('|win|') ? line.slice(5) : null});",
        """if (seat === 'p1' && (line.startsWith('|win|') || line === '|tie')) {
          // Channel 1 contains only side-1 knowledge. Keep each side's own
          // filtered history separate when constructing next-game features.
          setMemory={p1:structuredClone(trackers.p1.constraints),p2:structuredClone(trackers.p2.constraints)};
          emit({type:'end',winner:line.startsWith('|win|')?line.slice(5):null,
            public_summary:{p1:ots.summary(contexts5.p1,'p2',gameActions.p1),
              p2:ots.summary(contexts5.p2,'p1',gameActions.p2)}});
        }""")
    src=replace_once(src,"  scenario=msg.scenario||null;", """  publicSheets={p1:ots.sheet(Teams.unpack(msg.teams[1])),p2:ots.sheet(Teams.unpack(msg.teams[0]))};
  match=msg.match||{game:1,score:{p1:0,p2:0},history:[]};
  if(msg.new_set!==false)setMemory={};
  for(const seat of ['p1','p2'])trackers[seat].constraints=structuredClone(setMemory[seat]||{});
  gameActions={p1:[],p2:[]};
  scenario=msg.scenario||null;""")
    src=replace_once(src,"      delete pending[msg.seat];", "      gameActions[msg.seat].push({phase:p.choices[msg.index].startsWith('team ')?'preview':'battle',choice:p.choices[msg.index]});\n      delete pending[msg.seat];")
    # Baseline snapshots stay on the historical bridge, never this new encoder.
    (ROOT/'tools/stage6_bridge.cjs').write_text(src,encoding='utf-8')

if __name__=='__main__':main()
