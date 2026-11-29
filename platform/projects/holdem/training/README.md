# Holdem 范围模型预训练

这条流水线用于预训练对手范围信念模型，并把小模型导出到浏览器。

## 1. 生成自对弈数据

```bash
cd platform/projects/holdem
node training/generate_selfplay.js --hands=3000 --out=training/data/selfplay.jsonl --fast=false
```

- 训练数据允许看到所有玩家手牌，用于生成标签；
- 运行时绝不读取这些标签；
- `--fast=false` 使用完整 AI 搜索；小规模冒烟测试可用默认 `--fast`。

## 2. Torch 训练

```bash
python training/train_range_model.py \
  --data training/data/selfplay.jsonl \
  --out training/out \
  --epochs=20 \
  --hidden=128 \
  --label-mode=rankpair
```

当前模型输出 91 个 rank-pair 类；运行时再展开成 52×52 / 1326 具体组合。
花色级别的后验仍由 `ai.js` 的在线 52×52 贝叶斯矩阵负责。

## 3. 导出到浏览器

训练脚本会生成：

```text
training/out/range-model.js
```

复制到：

```text
web/range-model.js
```

页面已经按以下顺序加载：

```text
engine.js
range-model.js
range-model-runtime.js
ai.js
```

## 4. 运行时

- 简单/中等：不加载预训练先验；
- 困难/地狱：预训练模型先验 + 在线 52×52 贝叶斯矩阵；
- 在线矩阵继续根据公开行动和摊牌更新，作为轻量微调层；
- 预训练权重在浏览器中只做前向推理，不反传。

## 5. 数据规模与质量

当前仓库内包含一个 300 手牌的冒烟模型，只用于验证流水线。

要得到真正更强的模型，建议：

- 至少 10 万～50 万决策；
- 包含不同人数、规则、筹码深度；
- 保留独立验证集；
- 用验证 log loss / Top-K 选择模型；
- 再导出到 `web/range-model.js`。

## 策略分布数据实验

生成器支持：

```bash
--policy=heuristic   # 贴近手牌强度的行为策略，当前验证效果最好
--policy=mix         # 较宽的行为混合
--policy=full        # 对每个状态展开所有合法动作并做策略权重采样
```

实验结论：

- heuristic：258k 样本，val loss 4.405，Top-5 9.28%；
- mix：75k 样本，val loss 4.522，Top-5 7.18%；
- full：212k 样本，val loss 4.848，Top-5 5.70%。

完整动作分布并不自动带来更好的范围推断：把低概率动作也大量喂给模型，会增加噪声。
更合理的是在**行为策略分布**上采样，并对离线动作做 propensity 加权，而不是均匀展开。

## 全 AI 自对弈迭代（GAN-like 松类比）

```bash
python training/selfplay_loop.py --rounds=3 --hands=500 --epochs=8 --hidden=128
```

每一轮：

1. 0 号位也设置成 AI 难度；
2. 当前 `web/range-model.js` 作为所有 AI 的范围先验；
3. 收集全 AI 对抗轨迹，训练时所有手牌可见用于标签；
4. 重新训练 Torch 范围模型；
5. 新模型写回 `web/range-model.js`。

这不是严格 GAN（没有生成器/判别器），而是“当前模型改变对手行为 → 产生新数据 → 重新训练”的自对弈自举循环。

建议先用 `--fast` 跑通链路，再用完整 AI 搜索做正式训练。`--keep-only-better` 只在验证 loss 改善时替换线上权重。

## 四个难度牌桌的全 AI 自对弈

```bash
python training/four_table_selfplay.py --hands=300 --epochs=5
```

- 并行生成四张全 AI 牌桌：
  - 全 easy；
  - 全 medium；
  - 全 hard；
  - 全 hell；
- 每张牌桌 0 号位也是 AI；
- 使用当前 `web/range-model.js` 作为先验；
- 合并四张牌桌的数据训练一个难度条件模型；
- 默认不覆盖线上模型，确认后加 `--copy`。

## 深度可控模型实验

文件：`training/train_depth_model.py`

设计：

```text
共享 embedding
→ 4 个独立 residual refinement blocks
→ belief head：91 类 rank-pair
→ policy head：fold / check / call / raise
```

`depth = 1..4` 表示使用前几个 refinement block。  
温度不参与模型：行动概率为 `softmax(logits / T)`，与 depth 正交。

训练数据：

- belief：heuristic 258k 样本；
- policy：300 手全 AI 自对弈，6,707 条行动标签；
- 深度监督：每个 depth 出口都计算 belief/policy loss。

实验结果（验证集）：

```text
depth 1  best: belief loss ≈ 4.46, top5 ≈ 9.5%, policy acc ≈ 55%
depth 2  worse
depth 3  worse
depth 4  worse
```

结论：

```text
在固定特征 MLP 上简单增加 residual 深度，不能自动带来“思考更深”；
更多层只是增加非线性，容易过拟合，没有引入新的推理步骤。
```

真正的“思考深度”应该来自：

```text
lookahead / MCTS / rollouts
或
带状态的递归推理
```

而不是单纯堆叠 MLP 层。温度只控制动作采样随机性，保持独立。

## 独立 Policy / 决策模型

`training/train_policy_model.py`

输入仍是 493 维公开观测特征；输出：

```text
action: fold / check / call / raise
raise size: 5 个下注尺度桶
```

训练数据：

```text
heuristic 自对弈 policy-only 数据
3,000 手
74,997 条决策样本
```

验证集结果：

```text
action accuracy  81.4%
macro F1         0.7175
raise size acc   90.9%
```

温度在采样时单独作用，不进入网络；验证集 NLL 在 T≈0.75 最低。

注意：在同一模型上评估当前 AI 自对弈动作数据时：

```text
action accuracy  54.0%
macro F1         0.517
raise size acc   35.9%
```

说明存在明显的策略分布偏移；要用于当前 AI，必须用当前 AI 的 policy 数据重训或做域适配。

## Policy 泛化实验

- heuristic 验证：action acc 81.4%，macro F1 0.7175，size acc 90.9%；
- 当前 AI policy 数据验证：action acc 54.0%，macro F1 0.517，size acc 35.9%；
- 仅用当前 AI 数据训练：action acc 56.0%，size acc 62.4%（但数据仅 6.7k）；
- 从 heuristic 模型微调当前 AI 数据：action acc 57.7%，size acc 39.5%。

说明：策略分布偏移是主要瓶颈，少量目标域数据不足以同时恢复动作和加注尺度。

## 提升泛化的路线

1. 用当前 AI/四难度全 AI 生成大量 policy-only 数据；
2. 多域联合训练，加入 domain/difficulty 条件；
3. 域对抗或 mixture-of-experts；
4. 行动历史序列编码器；
5. 跨域评估：heuristic / AI / easy / hard / hell 分开报告；
6. 线上轻量微调最后层。

## Policy 泛化与可解释性

- 多域模型：`training/train_policy_multidomain.py`
- AI 域微调：`training/adapt_policy.py`
- 特征组置换重要性：`training/explain_policy_model.py`

多域训练结果（heuristic + 当前 AI，domain token + domain-balanced sampler）：

```text
heuristic val: acc 79.8%
AI val:        acc 48.5%
```

未能超过 heuristic-only 模型在 AI 域的 54%；少量 AI 数据无法覆盖目标策略分布。

heuristic policy 模型的特征组置换重要性：

```text
context          accuracy drop 0.385
street           drop 0.132
hole             drop 0.075
board            drop 0.068
difficulty       drop 0.041
target stats     drop 0.038
action sequence  drop 0.030
baseline accuracy 0.814
```

说明模型高度依赖底池/筹码/跟注等上下文，行动序列只做了压缩聚合，尚未充分利用顺序信息。

## Policy 域适应最终结果

- 完整微调（从 heuristic policy 模型出发，在 current-AI policy 上）：
  - action accuracy 57.7%；
  - raise size accuracy 39.5%。
- 仅微调 head（冻结 trunk）：
  - action accuracy 56.8%。
- 多域联合训练：
  - heuristic 79.8%，AI 48.5%。
- 结论：目标域数据量仍是主要瓶颈；少量 current-AI 数据无法同时恢复动作和尺度。

## 决策模型第三轮优化

新增特征：

```text
显式手牌强度 strength
strength²
是否对子
是否同花
```

并在当前 AI policy 数据上做域微调。

结果：

- heuristic 验证：
  - best action acc 84.97%
  - macro F1 0.766
  - size acc 90.4%
- current-AI 域微调：
  - action acc 约 59.0%
  - macro F1 0.50
  - size acc 约 43.5%

说明牌力显式特征提升了 in-domain 拟合和当前 AI 域动作模仿，但加注尺度仍受目标域数据限制。

## 花色置换数据增强

新增：

```text
training/train_policy_aug.py
```

德州扑克对四种花色的整体置换是等变的，因此对目标 AI policy 数据做花色置换，不改变动作标签。

流程：

1. 先按 gameId 划分训练/验证，避免同一局增强副本泄漏；
2. 只增强训练集；
3. 验证集保留原始牌面；
4. 保持原 MLP 结构不变。

当前 AI policy 数据（6,707 条）使用 12 倍花色增强：

```text
训练原始 5,317
增强后 69,121
验证原始 1,390
```

验证结果：

```text
action acc 56.98%
macro F1   0.5516
size acc   46.8%
```

对比此前 heuristic→AI 域微调：

```text
action acc 59.1%
size acc   39.9%
```

结论：花色增强显著提升了加注尺度泛化，但动作准确率没有超过域微调模型；当前最佳组合是“域微调负责动作，增强模型负责尺度”的候选集成方向。

## 从全 AI belief 轨迹恢复 policy 数据

新增：

```text
training/extract_policy_from_belief.py
```

四桌全 AI belief 数据本身没有 action 标签，但每一行的 history 是“行动前”快照。
按 `(gameId, handNo, history)` 分组后，下一组 history 的最后一条就是上一观察者的实际动作，
因此可以恢复每个真实决策点的 policy 标签。

结果：

```text
输入 belief 行      386,403
恢复 policy 行       85,516
```

用 recovered policy 数据从 heuristic 模型域微调：

```text
action accuracy  62.58%
macro F1         0.573
raise size acc   71.76%
```

相比之前 6,707 条 current-AI policy 数据的域微调：

```text
action 59.1% → 62.58%
size   39.9% → 71.76%
```

说明数据覆盖比结构更关键。

## PIMC 搜索原型（推演）

新增：

```text
web/pimc.js
training/pimc.js
training/bench_pimc.js
training/bench_pimc_depth.js
training/bench_pimc_decisions.js
```

搜索流程：

1. 克隆当前牌局；
2. 保留 Hero 手牌/公共牌；
3. 按公开行动范围采样对手手牌，不读取真实对手牌；
4. 枚举候选动作；
5. 候选动作后使用启发式 rollout 到终局；
6. 用公共随机数在相同采样世界上比较所有候选；
7. 选择平均筹码 EV 最高的动作；
8. `sims` 控制搜索深度，`temperature` 控制根节点采样，二者独立。

保护措施：候选加注限制为最小加注和半池，去掉 pot/all-in 以降低 PIMC 方差。

结果：

```text
决策级对比：98 个决策
PIMC vs heuristic: +1.56bb/决策，69.4% 决策更优

完整手牌：80 手
heuristic: +1.00bb/手
PIMC sims=4: +6.86bb/手
PIMC sims=8: +3.92bb/手

搜索深度：
sims=1 → 50.9% 决策胜率
sims=8 → 57.9% 决策胜率
```

## Value 模型

`training/train_value_model.py` 用终局筹码变化训练了价值网络；当前未来收益标签相关系数约 0.14，作为叶节点价值还不够可靠，因此 PIMC 原型主要使用终局 rollout 作为价值估计。

## CFR + 正式对局搜索模式

- `web/cfr_river.js`：heads-up river CFR+ 子博弈原型；
- `web/pimc.js`：
  - river 单挑时调用 CFR+；
  - 更早街道使用 range-conditioned PIMC；
  - 候选加注限制 min/半池。
- 正式对局默认接入：
  - 搜索预算由 AI 难度直接决定，不再使用 URL 开关；
  - 简单：不搜索；
  - 中等：PIMC sims=1，river CFR 16 次；
  - 困难：PIMC sims=2，river CFR 48 次；
  - 地狱：PIMC sims=3，river CFR 96 次；
  - 多人底池自动使用 range-conditioned PIMC，单挑 river 使用 CFR。

验证：

```text
river CFR 接入后完整对局 80 手：
heuristic +0.19bb/手
PIMC sims4 +1.87bb/手
PIMC sims8 +3.04bb/手

决策级：
+1.62bb/决策，67.6% 决策优于基线

深度：
sims1 50.8% → sims4 69.8%
```

## 价值模型现状

`train_value_model.py` 已用 futureUtility 标签训练，但相关系数约 0.13–0.14；
当前 CFR/PIMC 的叶节点价值仍主要由终局 rollout 提供，神经网络 value 尚未替换 rollout。

## CFR 全量迁移

PIMC 代码已删除，搜索统一为：

```text
web/cfr.js
```

- 支持所有街道、多人底池；
- Hero 枚举动作并维护 CFR+ regret matching；
- 对手按公开行动范围采样手牌，并对后续行动采样；
- 默认 AI 按难度使用不同搜索预算：
  - easy：不搜索；
  - medium：CFR iterations=2；
  - hard：iterations=4；
  - hell：iterations=6；
- 搜索失败回退 HoldemAI。

## Value 网络

`training/train_value_model.py` 使用 futureUtility 标签；大样本训练后相关系数约 0.14，
当前仍不足以替代 CFR 终局 rollout 价值，继续作为离线实验。

## 期望决策模型（不采样对手）

新增 `web/expectation.js`：
- 枚举当前对手范围（手牌组合 + 权重）；
- 不采样对手手牌，也不采样对手动作；
- 对每个 Hero 根动作做范围加权精确 EV；
- 当前只在 heads-up river 使用；多人/更早街道继续用 CFR 搜索。

与采样 CFR 对比（20 个随机 river 状态）：

```text
期望模型   EV 256.28 BB/决策，耗时约 534ms
采样 CFR   EV 241.22 BB/决策，耗时约 21ms
```

期望模型 EV 更高，但计算明显更慢；这是“精确期望 vs 采样近似”的典型 trade-off。

## GPU 向量化范围期望引擎

新增：

```text
training/gpu_range_engine.py
training/bench_gpu_streets.py
```

- 用 numba 构建 5 张牌强度查找表（2,598,960 项）；
- 7 张牌手牌在 GPU 上取 21 个 5 张子集的最大值；
- 枚举对手手牌与未来公共牌；
- 覆盖 river/turn/flop。

基准（单机，随机一个 Hero/board）：

```text
river   990 worlds       GPU 0.749s   CPU 0.084s
turn   45,540 worlds      GPU 0.553s   CPU 0.170s
flop 1,070,190 worlds     GPU 1.623s   CPU 2.185s
```

GPU 只有在足够大的 flop 批量上才优于 CPU；river/turn 的小批量被 kernel 启动和索引开销主导。

全 flop 22,100 个公共牌面，按单 flop 约 2.8s（生成+GPU 评估）估算，完整预计算约 17 小时，且还不含 Hero 范围、下注树和多方动作。

## 三种决策策略的模型性能对比

新增 `training/bench_three_strategies.js`：

- 全采样：所有街道使用 CFR 采样搜索；
- river 期望：river 使用精确范围期望，之前街道采样；
- turn+river 期望：turn 使用范围期望（枚举 river runout），river 使用精确期望，更早街道采样。

当前原型结果（test worlds 上评估动作 EV，单位 BB/决策）：

```text
turn 状态（n=2）
full sampling      9.344
turn+river exp     8.094

river 状态（n=20）
full sampling      4.970
river exp          4.267
```

结论：当前期望模型没有超过全采样；主要原因是：
- turn 期望忽略 river 下注树；
- 对手行动策略与评估策略不一致；
- 样本较小。

后续需要完整 turn+river 下注树与统一对手模型后再比较。
