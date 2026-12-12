"""Reproducible synthetic demonstration dataset, NOT recruiter ground truth."""
import csv, random, sys, json
from pathlib import Path
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import classification_report
import joblib
ROOT=Path(__file__).resolve().parents[1]/'backend'
sys.path.insert(0,str(ROOT))
from ml_service import similarity, FEATURES
rng=random.Random(42)
with (ROOT/'datasets/occupations.csv').open() as f: jobs=list(csv.DictReader(f))
rows=[]
for j in jobs:
    skills=j['skills'].split('|')
    for i in range(250):
        n=rng.randrange(6); have=rng.sample(skills,n)
        other=rng.choice([a for a in jobs if a!=j]); have+=rng.sample(other['skills'].split('|'),2)
        s=100*len(set(skills)&set(have))/5; e=rng.choice([33.33,66.67,100,100]); x=rng.choice([0,50,100,100]) if int(j['years']) else 100
        sim=similarity(skills,have)
        # Explicit simulated rubric, not independently assessed hiring outcomes.
        value=.6*s+.15*e+.2*x+.05*sim
        label=100 if value>=80 else 75 if value>=65 else 50 if value>=50 else 25
        rows.append([j['industry'],j['title'],f"{j['industry']}-{i}", '|'.join(have),s,e,x,sim,label,'synthetic_rubric'])
with (ROOT/'datasets/labeled_matches.csv').open('w',newline='') as f:
    w=csv.writer(f); w.writerow(['industry','job_title','applicant_id','skills',*FEATURES,'label','provenance']); w.writerows(rows)
X=[r[4:8] for r in rows]; y=[r[8] for r in rows]
a,b=next(GroupShuffleSplit(n_splits=1,test_size=.25,random_state=42).split(X,y,groups=[r[0] for r in rows]))
model=RandomForestClassifier(n_estimators=100,max_depth=10,random_state=42,class_weight='balanced')
model.fit([X[i] for i in a],[y[i] for i in a]); report=classification_report([y[i] for i in b],model.predict([X[i] for i in b]),zero_division=0,output_dict=True)
(ROOT/'models/evaluation.json').write_text(json.dumps({'warning':'Synthetic rubric replication only; not real recruitment validity','held_out_industries':sorted(set(rows[i][0] for i in b)),'metrics':report},indent=2))
joblib.dump(model,ROOT/'models/match_model.joblib',compress=3)
print('Trained',len(a),'rows; tested',len(b),'rows')
