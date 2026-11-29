#!/usr/bin/env python3
"""Multi-domain policy model: heuristic + current-AI trajectories.

The input gets a domain token so the shared trunk can learn domain-specific
calibration, while the action/size heads stay shared. Validation is reported
separately on both domains to detect strategy-distribution shift.
"""
import argparse,json,os,random,sys
from collections import Counter
from pathlib import Path
import numpy as np
import torch, torch.nn as nn
from torch.utils.data import Dataset,DataLoader,WeightedRandomSampler
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import policy_featurize,size_bin,macro_f1,ACTION_INDEX
from train_depth_model import ACTIONS

class DS(Dataset):
    def __init__(self,rows):
        self.x=torch.tensor([policy_featurize(r)+[float(r.get('_source',0))] for r in rows],dtype=torch.float32)
        self.y=torch.tensor([ACTION_INDEX.get(r.get('action'),1) for r in rows],dtype=torch.long)
        self.s=torch.tensor([size_bin(r) for r in rows],dtype=torch.long)
        self.m=torch.tensor([1.0 if r.get('action')=='raise' else 0.0 for r in rows],dtype=torch.float32)
    def __len__(self):return len(self.x)
    def __getitem__(self,i):return self.x[i],self.y[i],self.s[i],self.m[i]

class PolicyNet(nn.Module):
    def __init__(self,inp,hidden=256):
        super().__init__(); self.trunk=nn.Sequential(nn.Linear(inp,hidden),nn.ReLU(),nn.Dropout(.12),nn.Linear(hidden,hidden//2),nn.ReLU(),nn.Dropout(.08))
        self.action=nn.Linear(hidden//2,4); self.size=nn.Linear(hidden//2,5)
    def forward(self,x):
        h=self.trunk(x); return self.action(h),self.size(h)

def load(path,source):
    out=[]
    for line in open(path,encoding='utf-8'):
        try:r=json.loads(line);r['_source']=source;out.append(r)
        except:pass
    return out

def split_rows(rows,seed=31,frac=.15):
    groups=sorted(set(r['gameId'] for r in rows)); random.Random(seed).shuffle(groups); n=max(1,int(len(groups)*frac)); v=set(groups[:n])
    return [r for r in rows if r['gameId'] not in v],[r for r in rows if r['gameId'] in v]

def eval_loader(model,dl):
    model.eval(); yt=[];yp=[];sc=sn=0; nll=0;n=0
    with torch.no_grad():
        for x,y,s,m in dl:
            x,y,s,m=x.to(next(model.parameters()).device),y.to(next(model.parameters()).device),s.to(next(model.parameters()).device),m.to(next(model.parameters()).device)
            la,ls=model(x); p=la.argmax(1).cpu(); yt+=y.cpu().tolist();yp+=p.tolist()
            mm=m>0
            if mm.sum()>0: sc+=(ls[mm].argmax(1)==s[mm]).sum().item();sn+=int(mm.sum().item())
            nll+=torch.nn.functional.cross_entropy(la,y,reduction='sum').item();n+=len(y)
    return {'n':len(yt),'acc':sum(a==b for a,b in zip(yt,yp))/max(1,len(yt)),'f1':macro_f1(yt,yp),'size':sc/max(1,sn),'nll':nll/max(1,n)}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--heur',default='training/data/policy_heur.jsonl'); ap.add_argument('--ai',default='training/data/depth_policy.jsonl'); ap.add_argument('--out',default='training/out_policy_multi'); ap.add_argument('--epochs',type=int,default=6); ap.add_argument('--hidden',type=int,default=256); ap.add_argument('--lr',type=float,default=5e-4); a=ap.parse_args(); os.makedirs(a.out,exist_ok=True)
    h=load(a.heur,0); m=load(a.ai,1)
    ht,hv=split_rows(h); mt,mv=split_rows(m)
    tr=ht+mt; va_h=hv; va_m=mv
    ds=DS(tr); dvh=DataLoader(DS(va_h),batch_size=256); dvm=DataLoader(DS(va_m),batch_size=64)
    counts=Counter(int(y) for _,y,_,_ in ds); total=sum(counts.values()); weights=torch.tensor([total/(4*max(1,counts.get(i,0))) for i in range(4)],dtype=torch.float32)
    # domain-balanced sampler: each domain contributes similar mass
    n0=sum(1 for r in tr if r['_source']==0); n1=len(tr)-n0
    sw=[1.0/max(1,n0) if r['_source']==0 else 1.0/max(1,n1) for r in tr]
    sampler=WeightedRandomSampler(torch.tensor(sw,dtype=torch.double),len(sw),replacement=True)
    dl=DataLoader(ds,batch_size=256,sampler=sampler)
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu'); model=PolicyNet(ds.x.shape[1],a.hidden).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=a.lr,weight_decay=2e-4); ce=nn.CrossEntropyLoss(weight=weights.to(device),label_smoothing=.03); cs=nn.CrossEntropyLoss()
    best=-1
    for ep in range(1,a.epochs+1):
        model.train();tot=n=0
        for x,y,s,mk in dl:
            x,y,s,mk=x.to(device),y.to(device),s.to(device),mk.to(device);opt.zero_grad();la,ls=model(x);loss=ce(la,y)
            mm=mk>0
            if mm.sum()>0:loss=loss+.35*cs(ls[mm],s[mm])
            loss.backward();opt.step();tot+=loss.item()*len(y);n+=len(y)
        eh=eval_loader(model,dvh); em=eval_loader(model,dvm)
        print(f'epoch {ep} train {tot/n:.4f} heuristic {eh} ai {em}',flush=True)
        score=em['acc']+0.5*em['size']+0.2*eh['acc']
        if score>best:best=score;torch.save({'state_dict':model.state_dict(),'input_dim':ds.x.shape[1],'hidden':a.hidden,'domain_token':True},os.path.join(a.out,'policy_model.pt'))
    print('saved',a.out)

if __name__=='__main__':main()
