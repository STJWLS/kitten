import json,sys,random
from pathlib import Path
import torch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from train_policy_model import PolicyDataset
from train_policy_model import PolicyNet, split
rows=[]
for line in open('training/data/policy_heur.jsonl',encoding='utf-8'):
 try:rows.append(json.loads(line))
 except:pass
tr,va=split(rows,seed=11,frac=.15)
ds=PolicyDataset(va); sd=torch.load('training/out_policy/policy_model.pt',map_location='cpu'); m=PolicyNet(sd['input_dim'],hidden=sd['hidden']); m.load_state_dict(sd['state_dict']); m.eval()
x,y=ds.x,ds.y
with torch.no_grad(): base=(m(x)[0].argmax(1)==y).float().mean().item()
groups=[('hole',0,104),('board',104,364),('difficulty',364,372),('street',372,376),('target_stats',376,395),('action_sequence',395,475),('context',475,493)]
random.seed(3)
for name,a,b in groups:
 xx=x.clone(); perm=torch.randperm(len(xx));
 xx[:,a:b]=xx[perm,a:b]
 with torch.no_grad(): acc=(m(xx)[0].argmax(1)==y).float().mean().item()
 print(name, 'acc',round(acc,4),'drop',round(base-acc,4))
print('base',base)
