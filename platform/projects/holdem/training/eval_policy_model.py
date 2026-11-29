import argparse,json,sys,os
from pathlib import Path
import torch
from torch.utils.data import DataLoader
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import PolicyDataset, PolicyNet, macro_f1
ap=argparse.ArgumentParser(); ap.add_argument('--data',required=True); ap.add_argument('--model',default='training/out_policy/policy_model.pt'); a=ap.parse_args()
rows=[]
for line in open(a.data,encoding='utf-8'):
 try: rows.append(json.loads(line))
 except: pass
sd=torch.load(a.model,map_location='cpu'); m=PolicyNet(sd['input_dim'],hidden=sd['hidden']); m.load_state_dict(sd['state_dict']); m.eval()
ds=PolicyDataset(rows); dl=DataLoader(ds,batch_size=256)
ytrue=[];ypred=[];sc=sn=0
with torch.no_grad():
 for x,y,s,mask in dl:
  la,ls=m(x); p=la.argmax(1); ytrue+=y.tolist(); ypred+=p.tolist()
  if mask.sum()>0: sc+=(ls[mask>0].argmax(1)==s[mask>0]).sum().item(); sn+=int(mask.sum())
print({'n':len(rows),'action_acc':sum(a==b for a,b in zip(ytrue,ypred))/max(1,len(ytrue)),'macro_f1':macro_f1(ytrue,ypred),'size_acc':sc/max(1,sn)})
