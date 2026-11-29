global.window=global;global.setTimeout=()=>0;
require('./engine.js');require('./ai.js');require('./cfr.js');require('./expectation.js');
function rollout(g,hero,start){let guard=0;while(!g._lastHandResult&&guard++<200){const a=g.actor;if(a<0)break;let act=HoldemCFRSearch.policyAction(g,a);if(!g.act(act)){const p=g.players[a],tc=Math.max(0,g.currentBet-p.bet);g.act(tc>0?{type:'call'}:{type:'check'});}}return (g.players[hero].stack-start)/g.bb;}
function testEV(game,action,testWorlds){let tot=0,n=0;const start=game.players[0].stack;for(const w of testWorlds){const c=HoldemCFRSearch.clone(w);if(!c.act(action))continue;tot+=rollout(c,0,start);n++;}return n?tot/n:0;}
function makeState(street,seed){const g=new Holdem.Game({players:2,totalChips:20000,startingStack:10000,difficulties:{1:'medium'},sb:10,bb:20});g.start();const deck=Holdem.makeDeck();let s=seed;for(let i=deck.length-1;i>0;i--){s=(s*1103515245+12345)&0x7fffffff;const j=s%(i+1);[deck[i],deck[j]]=[deck[j],deck[i]];}const bl=street==='turn'?4:5;g.board=deck.splice(0,bl);g.players[0].hole=[deck.pop(),deck.pop()];g.players[1].hole=[deck.pop(),deck.pop()];g.street=street;g.actor=0;g.currentBet=100;g.pot=200;g.players[0].stack=9000;g.players[1].stack=9000;g.players[0].bet=100;g.players[1].bet=0;return g;}
function testWorlds(g,n=8){const out=[];for(let i=0;i<n;i++)out.push(HoldemCFRSearch.sampleWorld(g,0));return out;}
const out={turn:{n:0,full:0,turnExp:0,fullWins:0},river:{n:0,full:0,riverExp:0,fullWins:0}};
// turn states
for(let i=0;i<2;i++){const g=makeState('turn',100+i);const worlds=testWorlds(g,8);
 const fa=HoldemCFRSearch.solve(g,0,{iterations:2}).action;const te=HoldemExpectation.solveTurn(g,0,1).action;
 const fv=testEV(g,fa,worlds),tv=testEV(g,te,worlds);out.turn.n++;out.turn.full+=fv;out.turn.turnExp+=tv;if(tv>fv)out.turn.fullWins++;}
// river states
for(let i=0;i<20;i++){const g=makeState('river',200+i);const worlds=testWorlds(g,10);
 const fa=HoldemCFRSearch.solve(g,0,{iterations:2}).action;const re=HoldemExpectation.solve(g,0,1,{}).action;
 const fv=testEV(g,fa,worlds),rv=testEV(g,re,worlds);out.river.n++;out.river.full+=fv;out.river.riverExp+=rv;if(rv>fv)out.river.fullWins++;}
for(const k of ['turn','river']){const x=out[k];console.log(k,{n:x.n,full:(x.full/x.n).toFixed(3),exp:(x[k==='turn'?'turnExp':'riverExp']/x.n).toFixed(3),expWins:x.fullWins});}
