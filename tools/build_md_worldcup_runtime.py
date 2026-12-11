"""Create an isolated continuation, preserving the original M-D experiment sources."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def once(text,old,new):
    if text.count(old)!=1:raise RuntimeError('Expected one insertion: '+old[:100])
    return text.replace(old,new,1)

def main():
    source=(ROOT/'vgc_pipeline/md_v1.py').read_text()
    source=source.replace('from .md_v1_runtime import','from .md_v1_worldcup_runtime import')
    source=once(source,"migration':transfer_weights(self.policy,old['policy'])", "migration':transfer_weights(self.policy,old['policy'])")
    # Preserve Adam/RNG while making the changed dataset a new experiment with
    # local counters. No old rollout, evaluation or corpus state is imported.
    old="""        else:
            atomic_json(base.RUN/'initialization.json',{'source':str(source),
                'sha256':config['initial_checkpoint_sha256'],'migration':transfer_weights(self.policy,old['policy'])})
"""
    new="""        else:
            migration=transfer_weights(self.policy,old['policy'])
            self.optimizer.load_state_dict(old['optimizer'])
            self.rng.setstate(old['random']);t.set_rng_state(old['torch_rng'].cpu())
            t.cuda.set_rng_state_all([r.cpu() for r in old['cuda_rng']])
            migration.update(optimizer='Retained Adam moments and step state',previous_optimizer_imported=True)
            atomic_json(base.RUN/'initialization.json',{'source':str(source),
                'sha256':config['initial_checkpoint_sha256'],'migration':migration,
                'prior_training_decisions':config['lineage']['decisions'],
                'prior_optimizer_updates':config['lineage']['updates'],
                'counters':'New dataset revision uses local counters; cumulative totals are reported separately'})
"""
    source=once(source,old,new)
    source=once(source,"        base.Pipeline.publish_status(self,payload)","""        payload.update(dataset_revision='world-cup-20261209',
            prior_training_decisions=self.config['lineage']['decisions'],
            cumulative_training_decisions=self.config['lineage']['decisions']+self.decisions,
            cumulative_optimizer_updates=self.config['lineage']['updates']+self.updates,
            training_team_mix=self.config['training_team_mix'],
            world_cup_split={'train':291,'validation':40,'test':80},
            final_test_used_for_training=False,final_test_used_for_checkpoint_selection=False)
        base.Pipeline.publish_status(self,payload)""")
    source=once(source,"script='tools/md_v1_'+self.config['mode']+'_bridge.cjs'", "script='tools/md_v1_cts_worldcup_bridge.cjs'")
    source=once(source,"'seed':[self.rng.randrange(65536) for _ in range(4)],'baseline_seats':[],", "'seed':s['evaluation_seeds'][s['game_number']-1] if s.get('evaluation_seeds') else [self.rng.randrange(65536) for _ in range(4)],'baseline_seats':[],")
    source=once(source,"'team_objects':teams,'teams':[x['id'] for x in teams]", "'evaluation_seeds':plan.get('game_seeds') if plan else None,'team_objects':teams,'teams':[x['id'] for x in teams]")
    a=source.index('    def evaluate(self):');b=source.index('    def run(',a)
    source=source[:a]+'''    def evaluate(self):
        import shutil
        t=self.torch;rng=self.rng.getstate();cpu=t.get_rng_state();gpu=t.cuda.get_rng_state_all()
        try:
            self.rng.seed(self.config['evaluation_seed']);t.manual_seed(self.config['evaluation_seed'])
            schedule=base.load_json(base.ROOT/self.config['validation_schedule'])
            if schedule['split']!='validation':raise RuntimeError('Routine evaluation must never load final-test fixtures')
            teams={x['id']:x for x in self.corpus['validation']};plans=[]
            for row in schedule['fixtures']:
                plans.append({'teams':[teams[k] for k in row['teams']],'seat':row['seat'],'game_seeds':row['game_seeds']})
            rows=[]
            for start in range(0,len(plans),len(self.workers)):
                chunk=plans[start:start+len(self.workers)]
                rows.extend(self.rollout(['baseline_mc']*len(chunk),self.corpus['validation'],True,bo3=False,plans=chunk))
            wins=sum(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2') for s in rows)
            draws=sum(s['winner'] is None for s in rows)
            result={'training_decisions':self.decisions,'cumulative_training_decisions':self.config['lineage']['decisions']+self.decisions,
                'sets':len(rows),'wins':wins,'draws':draws,'set_score':(wins+.5*draws)/len(rows),'battle_games':len(rows),
                'opponent':'Frozen M-D v1-cts checkpoint from before World Cup continuation',
                'pool':'40 World Cup validation teams; fixed four-leg team/seat-balanced schedule',
                'final_test_teams_used':0,'interpretation':'Development validation only; final 80-team holdout remains reserved'}
            self.last_evaluation=result;self.last_evaluation_decisions=self.decisions;self.evaluation_count+=1
            self.validation_games+=len(rows);atomic_json(base.RUN/'validation-latest.json',result)
            self.metric({'type':'evaluation',**result})
            best=base.load_json(base.RUN/'best-validation.json',{'set_score':-1})
            if result['set_score']>best['set_score']:
                temporary=base.RUN/'best-validation.pt.tmp'
                shutil.copy2(self.last_checkpoint,temporary);replace_with_retry(temporary,base.RUN/'best-validation.pt')
                atomic_json(base.RUN/'best-validation.json',result)
        finally:self.rng.setstate(rng);t.set_rng_state(cpu);t.cuda.set_rng_state_all(gpu)

'''+source[b:]
    source=source.replace("default='configs/md-v1-cts.json'", "default='configs/md-v1-cts-worldcup-20261209.json'")
    (ROOT/'vgc_pipeline/md_v1_worldcup.py').write_text(source,encoding='utf-8')
    runtime=(ROOT/'vgc_pipeline/md_v1_runtime.py').read_text()
    runtime=runtime.replace("'vgc_pipeline/md_v1.py','vgc_pipeline/md_v1_runtime.py','vgc_pipeline/md_v1_supervisor.py'", "'vgc_pipeline/md_v1_worldcup.py','vgc_pipeline/md_v1_worldcup_runtime.py','vgc_pipeline/md_v1_worldcup_supervisor.py'")
    runtime=runtime.replace("'data/md-v1/priors.json'", "'data/md-v1-worldcup-20261209/priors.json'")
    runtime=runtime.replace("'tools/md_v1_'+trainer.config['mode']+'_bridge.cjs'", "'tools/md_v1_cts_worldcup_bridge.cjs',trainer.config['validation_schedule']")
    (ROOT/'vgc_pipeline/md_v1_worldcup_runtime.py').write_text(runtime,encoding='utf-8')
    supervisor=(ROOT/'vgc_pipeline/md_v1_supervisor.py').read_text().replace("'vgc_pipeline.md_v1'", "'vgc_pipeline.md_v1_worldcup'").replace("'configs/md-v1-cts.json'", "'configs/md-v1-cts-worldcup-20261209.json'")
    (ROOT/'vgc_pipeline/md_v1_worldcup_supervisor.py').write_text(supervisor,encoding='utf-8')
    bridge=(ROOT/'tools/md_v1_cts_bridge.cjs').read_text().replace('../data/md-v1/priors.json','../data/md-v1-worldcup-20261209/priors.json')
    (ROOT/'tools/md_v1_cts_worldcup_bridge.cjs').write_text(bridge,encoding='utf-8')

if __name__=='__main__':main()
