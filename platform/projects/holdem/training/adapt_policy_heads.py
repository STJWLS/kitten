#!/usr/bin/env python3
import json,sys,os,random
from pathlib import Path
import torch,torch.nn as nn
from torch.utils.data import DataLoader
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import PolicyDataset,PolicyNet,macro_f1,split
ap=__import__('argparse').ArgumentParser(); ap.add_argument('--data',default='training/data/depth_policy.jsonl'); ap.add_argument('--model',default='training/out_policy/policy_model.pt'); ap.add_argument('--out',default='training/out_policy_heads'); ap.add_argument('--epochs',type=int,default=12); ap.add_argument('--lr',type=float,default=5e-4); a=ap.parse_args(); os.makedirs(a.out,exist_ok=True)
rows=[]
for line in open(a.data,encoding='utf-8'):
 try:rows.append(json.loads(line))
 except:pass
tr,va=split(rows,seed=23,frac=.2); ds=PolicyDataset(tr); dv=PolicyDataset(va)
sd=torch.load(a.model,map_location='cpu'); model=PolicyNet(sd['input_dim'],hidden=sd['hidden']); model.load_state_dict(sd['state_dict']); model.to(torch.device('cuda' if torch.cuda.is_available() else 'cpu')).eval()
for p in model.trunk.parameters(): p.requires_grad=False
opt=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=a.lr,weight_decay=2e-4); ce=nn.CrossEntropyLoss(label_smoothing=.02); cs=nn.CrossEntropyLoss()
best=0
for ep in range(1,a.epochs+1):
 model.train();tot=n=0
 for x,y,s,m in DataLoader(ds,batch_size=64,shuffle=True):
  x,y,s,m=x.to(next(model.parameters()).device),y.to(next(model.parameters()).device),s.to(next(model.parameters()).device),m.to(next(model.parameters()).device); opt.zero_grad();la,ls=model(x);loss=ce(la,y)
  if (m>0).sum()>0: loss=loss+.35*cs(ls[m>0],s[m>0])
  loss.backward();opt.step();tot+=loss.item()*len(y);n+=len(y)
 model.eval();yt=[];yp=[];sc=sn=0
 with torch.no_grad():
  for x,y,s,m in DataLoader(dv,batch_size=128):
   x,y,s,m=x.to(next(model.parameters()).device),y.to(next(model.parameters()).device),s.to(next(model.parameters()).device),m.to(next(model.parameters()).device)
   la,ls=model(x);p=la.argmax(1).cpu();yt+=y.cpu().tolist();yp+=p.tolist();mm=m>0
   if mm.sum()>0:sc+=(ls[mm].argmax(1)==s[mm]).sum().item();sn+=int(mm.sum().item())
 acc=sum(x==y for x,y in zip(yt,yp))/len(yt);f=macro_f1(yt,yp);sa=sc/max(1,sn);print(ep,round(acc,4),round(f,4),round(sa,4),flush=True)
 if acc>best:best=acc;torch.save({'state_dict':model.state_dict(),'input_dim':ds.x.shape[1],'hidden':sd['hidden']},os.path.join(a.out,'policy_model.pt'))
