#!/usr/bin/env python3
import argparse,json,sys,os,random
from pathlib import Path
import torch, torch.nn as nn
from torch.utils.data import DataLoader
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import PolicyDataset, PolicyNet, macro_f1, split
ap=argparse.ArgumentParser(); ap.add_argument('--data',default='training/data/depth_policy.jsonl'); ap.add_argument('--model',default='training/out_policy/policy_model.pt'); ap.add_argument('--out',default='training/out_policy_adapted'); ap.add_argument('--epochs',type=int,default=5); ap.add_argument('--lr',type=float,default=2e-4); a=ap.parse_args(); os.makedirs(a.out,exist_ok=True)
rows=[]
for line in open(a.data,encoding='utf-8'):
 try:rows.append(json.loads(line))
 except:pass
tr,va=split(rows,seed=23,frac=.2); ds=PolicyDataset(tr); dv=PolicyDataset(va)
sd=torch.load(a.model,map_location='cpu'); model=PolicyNet(sd['input_dim'],hidden=sd['hidden']); model.load_state_dict(sd['state_dict'])
device=torch.device('cuda' if torch.cuda.is_available() else 'cpu'); model.to(device)
opt=torch.optim.AdamW(model.parameters(),lr=a.lr,weight_decay=2e-4); ce=nn.CrossEntropyLoss(label_smoothing=.02); cs=nn.CrossEntropyLoss()
best=0
for ep in range(1,a.epochs+1):
 model.train(); lossn=0;n=0
 for x,y,s,m in DataLoader(ds,batch_size=64,shuffle=True):
  x,y,s,m=x.to(device),y.to(device),s.to(device),m.to(device); opt.zero_grad(); la,ls=model(x); loss=ce(la,y)
  if m.sum()>0: loss=loss+0.35*cs(ls[m>0],s[m>0])
  loss.backward();opt.step();lossn+=loss.item()*len(y);n+=len(y)
 model.eval(); yt=[];yp=[];sc=sn=0
 with torch.no_grad():
  for x,y,s,m in DataLoader(dv,batch_size=128):
   la,ls=model(x.to(device)); p=la.argmax(1).cpu(); yt+=y.tolist();yp+=p.tolist(); s=s.to(device)
   mm=(m>0).to(device)
   if mm.sum()>0: sc+=(ls[mm].argmax(1)==s[mm]).sum().item();sn+=int(mm.sum().item())
 acc=sum(x==y for x,y in zip(yt,yp))/max(1,len(yt)); f1=macro_f1(yt,yp); sa=sc/max(1,sn); print(ep,{'loss':lossn/n,'acc':acc,'f1':f1,'size':sa},flush=True)
 if acc>=best: best=acc; torch.save({'state_dict':model.state_dict(),'input_dim':ds.x.shape[1],'hidden':sd['hidden']},os.path.join(a.out,'policy_model.pt'))
