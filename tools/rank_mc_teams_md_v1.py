"""Rank historical M-C teams from recorded, balanced frozen comparison games."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT=Path(__file__).resolve().parents[1]

def main():
    totals=defaultdict(lambda:{'games':0,'wins':0,'draws':0})
    teams={};sources=[]
    for directory in ('compare5-20261104','compare5-20261106'):
        folder=ROOT/'artifacts'/directory
        corpus=json.loads((folder/'corpus.json').read_text())
        for split in ('train','validation','test'):
            for team in corpus.get(split,[]):teams[team['id']]=team
        dbpath=folder/'results.sqlite3'
        db=sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro',uri=True)
        used=0
        for (raw,) in db.execute("SELECT record FROM games WHERE status='complete'"):
            record=json.loads(raw)
            if 'stage5_final' not in record['models']:continue
            seat=record['models'].index('stage5_final');row=totals[record['teams'][seat]]
            row['games']+=1;row['wins']+=int(record['winner']==('Learner1' if seat==0 else 'Learner2'))
            row['draws']+=int(record['winner'] is None);used+=1
        db.close();sources.append({'path':str(dbpath.relative_to(ROOT)),'scored_stage5_final_games':used})
    ranked=[]
    for ident,counts in totals.items():
        if counts['games']<100 or ident not in teams:continue
        score=(counts['wins']+.5*counts['draws'])/counts['games']
        ranked.append({'id':ident,**counts,'win_score':score,'team':teams[ident]})
    ranked.sort(key=lambda r:(-r['win_score'],-r['games'],r['id']))
    out=ROOT/'data/md-v1-sources/mc-team-ranking.json'
    out.write_text(json.dumps({'method':'Stage5 Final pilot seat only, completed balanced offline comparison games; draws half point; >=100 games',
        'limitations':'Selection data, not an unbiased estimate against M-D opponents; former M-C holdout teams may now enter the new training pool',
        'sources':sources,'ranked':ranked},indent=2),encoding='utf-8')
    print(json.dumps({'ranked':len(ranked),'top':[{'id':r['id'],'games':r['games'],'win_score':round(r['win_score'],4)} for r in ranked[:12]]}))

if __name__=='__main__':main()
