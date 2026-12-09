"""Build isolated M-D adapters; historical M-C sources remain byte-for-byte intact."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def once(source,old,new):
    if source.count(old)!=1:raise RuntimeError(f'Expected one insertion: {old[:100]}')
    return source.replace(old,new,1)

def main():
    tactics=(ROOT/'tools/tactics_train5.cjs').read_text()
    tactics=once(tactics,"    if(status==='brn')values.atk*=.5;", """    const held=id(own?mon.item:(seen?.item??mon.item));
    if(held==='choiceband')values.atk*=1.5;
    if(held==='choicespecs')values.spa*=1.5;
    if(held==='assaultvest')values.spd*=1.5;
    if(status==='brn')values.atk*=.5;""")
    tactics=once(tactics,"    const category=foe.species.baseStats.atk>","    if(foe.moves.length>=4)return known; // A complete OTS/revealed moveset needs no invented STAB move.\n    const category=foe.species.baseStats.atk>")
    (ROOT/'tools/tactics_md_v1.cjs').write_text(tactics,encoding='utf-8')
    for mode,source in [('cts','stage5_bridge.cjs'),('ots','stage6_bridge.cjs')]:
        text=(ROOT/'tools'/source).read_text().replace('../vendor/pokemon-showdown/dist/sim','../vendor/pokemon-showdown-md-v1/dist/sim')
        text=once(text,"const FORMAT = 'gen9championsvgc2026regmc';","const FORMAT = 'gen9championsvgc2026regmd';")
        text=text.replace("require('./tactics_train5.cjs')","require('./tactics_md_v1.cjs')")
        text=once(text,'../data/usage/2026-09/priors.json','../data/md-v1/priors.json')
        (ROOT/f'tools/md_v1_{mode}_bridge.cjs').write_text(text,encoding='utf-8')

    source=(ROOT/'vgc_pipeline/stage6.py').read_text()
    source=source.replace('class Stage6(Stage5):','class MDV1(Stage5):').replace('Stage6(config).run','MDV1(config).run')
    source=once(source,'from .storage import atomic_json,replace_with_retry,latest_status',
        'from .storage import atomic_json,replace_with_retry,latest_status\nfrom .md_v1_runtime import initialize_md,transfer_weights,write_manifest')
    source=once(source,'base.Pipeline.__init__(self,config)','initialize_md(self,config)')
    source=once(source,"self.policy=Policy6(config['model']).cuda()", "self.policy=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda()")
    source=once(source,"self.frozen=Policy6(config['model']).cuda().eval()", "self.frozen=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda().eval()")
    source=once(source,"self.mentor=Policy5(old['config']['model']).cuda().eval()", "self.mentor=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda().eval()")
    source=once(source,"migrate_stage5(self.policy,old['policy'])", "transfer_weights(self.policy,old['policy'])")
    begin=source.index("        files=['vgc_pipeline/stage6.py'")
    end=source.index('        self.power_api=',begin)
    source=source[:begin]+"        write_manifest(self,ENCODING)\n"+source[end:]
    source=once(source,"if not isinstance(getattr(self,'policy',None),Policy6):return", "if not isinstance(getattr(self,'policy',None),(Policy5,Policy6)):return")
    source=once(source,"curriculum_phase='ots_bo1_transfer' if self.decisions<self.config['ots_bo1_decisions'] else 'ots_bo3_set_selfplay'", "curriculum_phase='md_v1_'+self.config['mode']+'_'+self.config['battle_mode']")
    source=once(source,"playing_strength='Experimental OTS/BO3 transfer; full-set validation required'", "playing_strength='M-D v1 feasibility prototype; not promoted or ladder validated'")
    source=once(source,"            if time.time()>=deadline:","""            if self.decisions>=self.config['pilot_training_decisions']:
                self.checkpoint()
                atomic_json(base.CONTROL,{'action':'pause','origin':'pilot_budget','requested_at':time.time()})
                raise WindowPaused('Feasibility decision budget reached; saved for manual continuation')
            if time.time()>=deadline:""")
    source=once(source,"script='tools/stage6_bridge.cjs'", "script='tools/md_v1_'+self.config['mode']+'_bridge.cjs'")
    source=once(source,"bo3=self.decisions>=self.config['ots_bo1_decisions'] if bo3 is None else bo3", "bo3=self.config['battle_mode']=='bo3' if bo3 is None else bo3")
    reset="""            # The learner retains recurrent set memory. The original frozen BO1
            # baseline has its original game-local memory and a naive OTS adapter.
            if s['opponent']=='baseline5':
                other='p2' if s['seat']=='p1' else 'p1';s['hidden'][other]=t.zeros(1,self.mentor.hidden,device=self.device)
"""
    source=once(source,reset,'')
    source=once(source,"teams=plan['teams'] if plan else [dict(self.rng.choice(pool)) for _ in range(2)]", "teams=plan['teams'] if plan else [dict(x) for x in self.rng.choices(pool,weights=[x.get('sampling_weight',1) for x in pool],k=2)]")
    # The same rollout supports CTS BO1 and OTS BO3. Only OTS emits public set summaries.
    source=once(source,"s['public_history'].append({'winner':winner,'views':msg['public_summary']})", "s['public_history'].append({'winner':winner,'views':msg.get('public_summary',{})})")
    source=once(source,"                if role=='baseline5':messages=[{**m,'observation':m['observation'][:3241]} for m in messages]\n",'')
    source=once(source,"'teacher':None if msg['phase']=='preview' else tactical_indices(msg)","'teacher':None")
    source=source.replace("'baseline5'","'baseline_mc'")
    source=once(source,"True,bo3=True,plans=plans", "True,bo3=self.config['battle_mode']=='bo3',plans=plans")
    source=once(source,"Frozen Stage5 Final with naive OTS input adapter; game-local memory", "Frozen M-C initialization checkpoint, same updated M-D engine and information rules")
    source=once(source,"        except WindowPaused as exc:self.checkpoint();self.status('paused_deadline',str(exc),force=True)",
        "        except WindowPaused as exc:self.checkpoint();self.status('paused_budget' if self.decisions>=self.config['pilot_training_decisions'] else 'paused_deadline',str(exc),force=True)")
    source=once(source,"p.add_argument('--config',default='configs/stage6-20261120.json')", "p.add_argument('--config',default='configs/md-v1-cts.json')")
    source=once(source,"    config=base.load_json(base.ROOT/a.config);", "    global ENCODING\n    config=base.load_json(base.ROOT/a.config);ENCODING=config['encoding'];")
    source=source.replace('through stage6.ps1','through md-v1.ps1')
    (ROOT/'vgc_pipeline/md_v1.py').write_text(source,encoding='utf-8')
    supervisor=(ROOT/'vgc_pipeline/stage6_supervisor.py').read_text().replace('vgc_pipeline.stage6','vgc_pipeline.md_v1').replace('configs/stage6-20261120.json','configs/md-v1-cts.json')
    supervisor=once(supervisor,"            if entry['exit_code']==0 and state.get('state')=='pilot_complete':publish('pilot_complete');return",
        "            if entry['exit_code']==0 and state.get('state') in ('pilot_complete','paused_budget'):publish(state['state']);return")
    (ROOT/'vgc_pipeline/md_v1_supervisor.py').write_text(supervisor,encoding='utf-8')

if __name__=='__main__':main()
