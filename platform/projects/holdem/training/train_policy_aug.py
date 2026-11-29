#!/usr/bin/env python3
"""Policy training with suit-permutation augmentation.

No architecture changes: same 497-feature MLP, action head and size head.
Poker is invariant under a permutation of the four suits, so applying a suit
permutation to hole/board is a label-preserving augmentation.

Training/validation is split by game first; only training games are augmented.
"""
import argparse,json,os,random,sys
from collections import Counter
from pathlib import Path
import numpy as np
import torch, torch.nn as nn
from torch.utils.data import DataLoader,WeightedRandomSampler
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import PolicyDataset,PolicyNet,split,macro_f1,ACTION_INDEX
from train_depth_model import ACTIONS
SUITS=['s','h','d','c']

def permute_cards(cards,p):
    for c in cards:
        if c.get('s') in p: c['s']=p[c['s']]

def permute_row(row,p):
    r=json.loads(json.dumps(row))
    permute_cards(r.get('observerHole',[]),p)
    permute_cards(r.get('board',[]),p)
    if 'targetHole' in r: permute_cards(r['targetHole'],p)
    return r

def augment(rows,copies,seed=5):
    rnd=random.Random(seed); out=[]
    for r in rows:
        out.append(r)
        for _ in range(copies):
            p=dict(zip(SUITS,SUITS)); vals=list(p.values()); rnd.shuffle(vals); p=dict(zip(SUITS,vals))
            out.append(permute_row(r,p))
    return out

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--data',default='training/data/depth_policy.jsonl'); ap.add_argument('--out',default='training/out_policy_aug'); ap.add_argument('--copies',type=int,default=12); ap.add_argument('--epochs',type=int,default=8); ap.add_argument('--batch',type=int,default=256); ap.add_argument('--hidden',type=int,default=256); ap.add_argument('--lr',type=float,default=6e-4); ap.add_argument('--init',default='',help='optional base policy_model.pt'); ap.add_argument('--replay-heur',default='',help='optional heuristic rows for replay'); ap.add_argument('--replay-weight',type=float,default=0.25); a=ap.parse_args(); os.makedirs(a.out,exist_ok=True)
    rows=[]
    for line in open(a.data,encoding='utf-8'):
        try:rows.append(json.loads(line))
        except:pass
    tr,va=split(rows,seed=23,frac=.2)
    tr_aug=augment(tr,a.copies)
    if a.replay_heur:
        hr=[]
        for line in open(a.replay_heur,encoding='utf-8'):
            try:hr.append(json.loads(line))
            except:pass
        ht,hv=split(hr,seed=31,frac=.15)
        tr_aug += augment(ht,a.copies)
    print('train originals',len(tr),'augmented',len(tr_aug),'val',len(va),flush=True)
    ds=PolicyDataset(tr_aug); dv=PolicyDataset(va)
    counts=Counter(int(y) for _,y,_,_ in ds); total=sum(counts.values()); weights=torch.tensor([total/(4*max(1,counts.get(i,0))) for i in range(4)],dtype=torch.float32)
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    if a.init:
        sd=torch.load(a.init,map_location='cpu'); model=PolicyNet(sd['input_dim'],hidden=sd['hidden']); model.load_state_dict(sd['state_dict']); print('init from',a.init,flush=True)
    else:
        model=PolicyNet(ds.x.shape[1],hidden=a.hidden)
    model.to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=a.lr,weight_decay=3e-4); ce=nn.CrossEntropyLoss(weight=weights.to(device),label_smoothing=.03); cs=nn.CrossEntropyLoss()
    dl=DataLoader(ds,batch_size=a.batch,shuffle=True); dvdl=DataLoader(dv,batch_size=256)
    best=0
    for ep in range(1,a.epochs+1):
        model.train();tot=n=0
        for x,y,s,m in dl:
            x,y,s,m=x.to(device),y.to(device),s.to(device),m.to(device);opt.zero_grad();la,ls=model(x);loss=ce(la,y)
            mm=m>0
            if mm.sum()>0:loss=loss+.35*cs(ls[mm],s[mm])
            loss.backward();opt.step();tot+=loss.item()*len(y);n+=len(y)
        model.eval();yt=[];yp=[];sc=sn=0
        with torch.no_grad():
            for x,y,s,m in dvdl:
                x,y,s,m=x.to(device),y.to(device),s.to(device),m.to(device);la,ls=model(x);p=la.argmax(1).cpu();yt+=y.cpu().tolist();yp+=p.tolist();mm=m>0
                if mm.sum()>0:sc+=(ls[mm].argmax(1)==s[mm]).sum().item();sn+=int(mm.sum().item())
        acc=sum(x==y for x,y in zip(yt,yp))/len(yt);f=macro_f1(yt,yp);sa=sc/max(1,sn);print(f'epoch {ep} loss {tot/n:.4f} acc {acc:.4f} f1 {f:.4f} size {sa:.4f}',flush=True)
        if acc>best:best=acc;torch.save({'state_dict':model.state_dict(),'input_dim':ds.x.shape[1],'hidden':model.trunk[0].out_features},os.path.join(a.out,'policy_model.pt'))
    print('best',best,'saved',a.out)

if __name__=='__main__':main()
