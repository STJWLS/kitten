#!/usr/bin/env python3
"""Train a chip-EV value model from terminal-outcome self-play rows."""
import argparse,json,os,random,sys
from pathlib import Path
import numpy as np
import torch,torch.nn as nn
from torch.utils.data import Dataset,DataLoader
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_depth_model import policy_featurize

class VD(Dataset):
    def __init__(self,rows):
        self.x=torch.tensor([policy_featurize(r) for r in rows],dtype=torch.float32)
        self.y=torch.tensor([float(r.get('utility',0)) for r in rows],dtype=torch.float32)
    def __len__(self):return len(self.x)
    def __getitem__(self,i):return self.x[i],self.y[i]

class VNet(nn.Module):
    def __init__(self,inp,hidden=256):
        super().__init__(); self.net=nn.Sequential(nn.Linear(inp,hidden),nn.ReLU(),nn.Dropout(.1),nn.Linear(hidden,hidden//2),nn.ReLU(),nn.Linear(hidden//2,1))
    def forward(self,x):return self.net(x).squeeze(-1)

def split(rows,seed=41,frac=.15):
    groups=sorted(set(r['gameId'] for r in rows)); random.Random(seed).shuffle(groups); n=max(1,int(len(groups)*frac)); v=set(groups[:n])
    return [r for r in rows if r['gameId'] not in v],[r for r in rows if r['gameId'] in v]

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--data',default='training/data/value_heur.jsonl');ap.add_argument('--out',default='training/out_value');ap.add_argument('--epochs',type=int,default=15);ap.add_argument('--batch',type=int,default=256);ap.add_argument('--hidden',type=int,default=256);ap.add_argument('--lr',type=float,default=6e-4);a=ap.parse_args();os.makedirs(a.out,exist_ok=True)
    rows=[]
    for line in open(a.data,encoding='utf-8'):
        try:rows.append(json.loads(line))
        except:pass
    tr,va=split(rows);ds=VD(tr);dv=VD(va)
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu');model=VNet(ds.x.shape[1],a.hidden).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=a.lr,weight_decay=1e-4);lossf=nn.SmoothL1Loss(beta=1.0)
    dl=DataLoader(ds,batch_size=a.batch,shuffle=True);dvdl=DataLoader(dv,batch_size=a.batch)
    best=99
    for ep in range(1,a.epochs+1):
        model.train();tot=n=0
        for x,y in dl:
            x,y=x.to(device),y.to(device);opt.zero_grad();p=model(x);loss=lossf(p,y);loss.backward();opt.step();tot+=loss.item()*len(y);n+=len(y)
        model.eval();err=0;n=0;preds=[];trues=[]
        with torch.no_grad():
            for x,y in dvdl:
                x,y=x.to(device),y.to(device);p=model(x);err+=torch.abs(p-y).sum().item();n+=len(y);preds.extend(p.cpu().tolist());trues.extend(y.cpu().tolist())
        mae=err/n;corr=float(np.corrcoef(preds,trues)[0,1]);print(f'epoch {ep} loss {tot/n:.4f} mae {mae:.3f} corr {corr:.3f}',flush=True)
        if mae<best:best=mae;torch.save({'state_dict':model.state_dict(),'input_dim':ds.x.shape[1],'hidden':a.hidden},os.path.join(a.out,'value_model.pt'))
    print('saved',a.out)

if __name__=='__main__':main()
