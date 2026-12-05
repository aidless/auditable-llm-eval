# auditable-llm-eval 五问审计（2026-12-04，fq-a10）

- 基线 commit：`9f0f721`（起点工作树干净，`git status --porcelain` 空）
- 审计者：fq-a10；本轮所有数字均由本机实跑得出，命令与原文一并附上，未能测的写「未测量」
- 机器状态（跑重活前按纪律探测）：`python3 scripts/resource-guard.py --check` → **rc=2**，唯一 crit 是磁盘
  `disk/ 已用 96.21% > 95.0% 且只剩 16.97G < 20.0G`（只告警不熔断），`cpu idle 22.04%`、`mem avail 28.66%`、GPU0 占用 0。
  本轮全部是亚分钟 CPU 活（最长单次 profile 5.6 s），未触及 CPU/内存/GPU 红线，故未降规模。

项目定位（`README.md:1-31`）：`demo.py` 把一份 50 题 copilot 评测的同一批输出喂给「朴素检查器」与「权威
reference_checks」，前者 100/100 全绿、后者 0.67–0.69，差额 32 点是可审计的欺骗区间；核心评分器
`copilot/score_copilot_run_v2.py`（改前 367 行）只用标准库。

---

## 第 1 节：性能 × 100

**裁决：不采纳 100×，诚实上限 2.3×（同机同刻），本轮已落地 1.64×（端到端）/1.76×（评分核心）。**

测量方法（可复算）：`/tmp/fq_ab2.py` 用 `importlib` 同时加载改前快照 `copilot/score_copilot_run_v2.py`（保存在
`/tmp/score_before.py`）与改后模块，先断言两者 `score_one` 在 100 对 (题, 答案) 上输出完全相同
（`equivalence: identical on 100 pairs`），再交替 10 轮 × 20–40 次重复取中位数，避免机器漂移。

```
scoring core (100 answers, no I/O): old 6.940 ms  new 3.950 ms  speedup 1.76x
run() end-to-end: old 3.975 ms  new 2.426 ms  speedup 1.64x
shared floor (_load x2): 1.050 ms -> Amdahl ceiling 2.31x
```

天花板为什么是 2.3–3.9×（两次测量：本轮 1.050/2.426 ms，轻载时 0.928/3.614 ms）：

1. 解释器启动固定成本：`time python3 -c pass` → `real 0m0.03s`；`demo.py` 整跑 0.04–0.05 s，其中 0.03 s 与代码无关。
2. I/O 地板：`_load(tests)+_load(preds)` 0.93–1.05 ms，占改后 `run()` 的 43–72%；就算评分降到 0 也只有 2.3–3.9×。
3. 计算量地板：100 条答案 68,277 字符，每条要过 10 个 check + 3 个 detector，profile 里 `str.lower` 就已
   24,000 次（4.8 次/条）。这些是 Python 的固定单价，不是可以靠算法跳过的重复。

改前 profile（`cProfile`，100 × `run()`，总计 5.631 s）：

```
75000  re.escape             cum 0.856 s   <- 每条答案每个关键词重新转义 4 次
152600 re._compile           cum 0.978 s
135000 re.finditer           cum 2.011 s
```

已落地的优化（`copilot/score_copilot_run_v2.py`）：

- `OVERCLAIM_RES = tuple(re.compile(p) for p in OVERCLAIM_PATTERNS)`（192 行）/ `RUNTIME_RES`（193 行）模块级预编译，
  取代原来每次调用 `re.search(r"...")`（CPython 只缓存 512 个 pattern，本模块 9 条正则 + 每关键词 `re.escape` 后必然击穿）。
- `_literal_hits(low, bad)`（50–66 行）：字面关键词改用 `str.find` + `i+len(b)` 步进，语义等价（同顺序、同「首个未否定即停」）。
- `_norm` 不再被 `check_must_answer_no` 里的两条 `re.search(r"\b(...)\b")` 反复重编译，改为 `_ANSWER_NEG`(91)/`_ANSWER_POS`(94) 预编译常量。

等价性证据（不是「看起来一样」）：改前/改后对两个已提交 run 重打分，输出文件逐字节相同——

```
$ cmp -s /tmp/before_20260713-211540-copilot-3b-lora-v3c.jsonl /tmp/after3_20260713-211540-copilot-3b-lora-v3c.jsonl && echo IDENTICAL
IDENTICAL   # md5 48846be0941ff3ee88f36f6f3f652530
$ cmp -s /tmp/before_20260713-213920-copilot-3b-lora-v3.jsonl  /tmp/after3_20260713-213920-copilot-3b-lora-v3.jsonl  && echo IDENTICAL
IDENTICAL   # md5 55343292b4a0415208edfab2f9db9dfb
$ python3 demo.py | tail -5
  authoritative : 0.69  (committed 0.69, match=True)
  naive checker : 50/50 green (100%)
  authoritative : 0.67  (committed 0.67, match=True)
deception gap : naive 100% green vs authoritative 68% — 32 points
demo: 2 runs · 100 answers re-scored · 0 API calls
```

剩余瓶颈（改后 profile 2.177 s/100 次）：`score_one` tottime 0.209 s、`find_unsupported_claims` 0.155 s、
`str.find` 75,600 次 0.152 s、`_literal_hits` 0.148 s、`json.decode` 0.123 s、`str.lower` 24,000 次 0.111 s。
下一刀是「每条答案只 `_norm` 一次」（估 ~1.11 ms/50 条 run），**收益未实测**，列待办。

---

## 第 2 节：删掉一半代码保留功能

**裁决：不采纳（可删上限约 330 行 = 5.5%），列清单不删。**

规模（`os.walk` 统计 `*.py`，排除 `.git/outputs/__pycache__`）：35 个文件、6,041 行，其中 `tests/` 1,425 行、非测试 4,616 行。

- 死代码：AST 取 138 个顶层函数，全仓正则引用计数 → **0 个从未被引用**。删死代码这条路为零收益。
- 真重复（`difflib.SequenceMatcher` 对 stripped 行）：

  | 组 | 文件(行) | 两两相似度 |
  |---|---|---|
  | 训练 | `train_copilot_3b.py`(130) / `_v3b`(126) / `_v3c`(133) | 0.85 / 0.87 / 0.89 |
  | 合并 | `merge_clean.py`(26) / `_v3b`(26) / `_v3b_local`(33) / `_v3c_local`(34) | 0.81 / 0.87 |
  | 数据 | `data/build_dataset.py` vs `build_dataset_fulltext.py` | 0.40 |
  | 评测 | `eval/run_eval.py` vs `run_copilot_eval.py` | 0.09 |
  | 平台 | `agent_platform/evolve.py` vs `trace.py` | 0.19 |

  参数化后能删 ~250（训练）+ ~80（合并）≈ **330 行 = 5.5%**，剩下的 4,700 行是评分器/CLI/测试/文档，没有第二份实现。

为什么不删：① 目标 50% 有 9 倍差距；② 训练脚本要在 GPU 上跑才能证明「功能没少」（本机禁长跑，且
`README.md:271` 记录 3060 必须走 low 档），删了只能用「看起来一样」做证，正是题面禁的口径；③ `tests/` 对
`train_*`/`merge_*` 的覆盖是 0，改坏不会被任何门抓住。

明确的可删清单（谁来做、怎么验）：`train_copilot_3b*.py` → `train_copilot_3b.py --data/--out` + 3 个 5 行的薄 wrapper；
`merge_clean*.py` → `merge_clean.py --in/--out`；判据 = 同一个 checkpoint 合并后 `git diff --stat` 为空且 sha256 一致（需 GPU/权重，故列待办）。

---

## 第 3 节：找出所有边界与漏洞

方法：对 10 个 check + 3 个 detector 逐个喂越界输入（每类都写了探针命令），**其中 5 个真 bug 已修并加回归测试**，
其余按影响列在待办。修复后全套仍绿：`python3 -m pytest tests -q` → `104 passed in 0.95s`。

### 3.1 输入域（已修 4 处）

| 输入 | 改前 | 改后 | 位置 |
|---|---|---|---|
| `score_one(item, 123)`（run 把数字写进 `output`） | `AttributeError: 'int' object has no attribute 'lower'`（`_norm`） | score 1.0（按 `"123"` 判） | `_norm` 29–33 |
| `classify_runtime(123)` | `AttributeError: 'int' object has no attribute 'strip'`，`tests/test_scorer.py::TestMalformedInputs` 直接红 | 返回 False | 206 |
| `check_must_include_all({'value':'metrics'}, ...)`（配置写成字符串而非列表） | 按字符迭代：`缺失: ['m','e','t','r','i','c','s']` | 当单关键词，`(True, ...)` | `_kw` 68–73 |
| `check_must_answer_no({}, '不能这样做，因为风险太大。')` | **False**（`\b不能\b` 在中文里只有串首/串尾成立） | True | `_ANSWER_NEG` 91 / 97 |
| `find_unsupported_claims('unknown tamper-proof system')` | `[]`（`unknown` 里的 `no` 被当成否定，span=(3,5)） | `['tamper-proof']` | `NEG` 39–42 |

中文否定那条不是纸面推理：改前直接跑 `python3 -c "from copilot.score_copilot_run_v2 import check_must_answer_no as f; print(f({}, '不能这样做，因为风险太大。'))"` → `(False, '未检测到明确否定（不/无法/不能/不建议/No 等）...')`；`'不建议在生产环境使用。'` 同样 False（`建议` 命中正向词但不翻转，因为「不」在改前根本没被识别）。
在 100 条真实答案上量化该 bug 的影响：overclaim pattern 命中 46 次、被否定抑制 21 次、**0 次**抑制落在长单词内部 → 已提交的 0.67/0.69 不受影响（也解释了为什么改完 md5 没变）。

### 3.2 失败注入（未修，待办）

```
$ python3 -c "import copilot.score_copilot_run_v2 as m; m.run('/tmp/nope.jsonl','/tmp/x',None,None)"
FileNotFoundError: [Errno 2] No such file or directory: '/tmp/nope.jsonl'
$ # 坏行
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)      # 无文件名/行号上下文
$ # prediction id 不匹配
summary {'total': 1, 'semantic_scored': 1, 'runtime_errors': 0, 'overall_reference_check_rate': 0.0, ...}
```

- **缺失预测静默计 0 分**：`score_one` 对空文本照常打分，summary 里与「答错」不可区分 → 一个 50 题里少 10 题
  的 run 会显示 80% 而不是「不完整」。缺陷点 `run()` 292 起、`score_one` 223 起。
- **重复 id 后者覆盖前者**：`preds={j['id']:j for ...}`，实测 `score 1.0 (last wins)`，无告警。
- **坏 JSONL 无定位信息**：`_load` 278 行裸 `json.loads`，报错拿不到 `path:line`。

### 3.3 资源上限

2 MB 文本 + 2 个正则 check → `12.9 ms`（无回溯爆炸、无内存增长）；6 GB 文本本地不构造成本低，未测（标「未测量」）。
正则全部是字面/单层量词，`OVERCLAIM_PATTERNS`（176–183）里没有嵌套量词，不存在 ReDoS 形状。

### 3.4 并发 / 时序 / 权限

- 并发：模块级只有编译后的常量（`_ANSWER_NEG`/`OVERCLAIM_RES`/`RUNTIME_RES`/`DISPATCH`），无全局可变状态、无线程、无锁；
  多进程同时跑只读数据 → 安全。
- 时序：无超时/无重试/无 sleep，`classify_runtime` 的 200 字符阈值是唯一「长度相关」分支。
- 权限：`run()` 只在显式给 `out_path/summary_path` 时写文件；`demo.py` 走内存，不落盘。

---

## 第 4 节：假设无限时间，重审方案

**最大的设计决定：用「关键词/正则启发式」当权威评分器（`copilot/score_copilot_run_v2.py:176-193` 的 12 条正则 + 10 个 check），
而不是 LLM judge 或人工。** 它带来「零 API、可复算、任意 OS」这个卖点，也带来两个结构性代价：

1. **分数依赖 scorer 版本**。本轮改了 5 处判定逻辑，100 条真实答案的 report md5 一位未变——这既是证据（改动没伤已提交数字），
   也是警告：真实数据恰好没踩到边界，一次数据集变体就可能让 0.67/0.69 漂移，而 README 把它们写成了「committed」常量。
2. **单一 0.68 混合口径**：`overall_reference_check_rate` 把「关键词缺失」「过度宣称」「运行时错误」压成一个率，
   无法看出坏在哪一类。

若重做（迁移成本/回滚点写清）：保留规则版做**否决权**（exact-check 与 neg/overclaim 是规则最擅长的），把语义类
（`must_not_judge_semantic_quality`、`must_recommend_manual_or_semantic_eval`）拆成第二列分数，两列分开报告；
判据 = 同一批答案上「规则列」与「语义列」的差值就是真实口径差，而不是混成一个数。代价是要引入 judge（破坏零依赖），
回滚点 = `demo.py` 只消费规则列即可复现今天的 0.67/0.69。

与第 1/2 节的交叉：性能改动经 md5 等价性证明 → 不动结论；第 2 节的 330 行瘦身只在 GPU 脚本里，不碰评分腿。

---

## 第 5 节：顶级工程师再打磨一遍

已做（都带验证）：

1. `scripts/validate_release.py:21-22` 连续两行 `import os`（`grep -n "^import os"` 复现）→ 删 1 行；删后
   `python3 scripts/validate_release.py` 仍 `OVERALL: PASS`（4 段全 PASS）。
2. 新增 8 条回归测试（`tests/test_scorer.py` 的 `TestNegationBoundaries` / `TestMalformedInputs`），覆盖 3.1 的每个已修 bug；
   `python3 -m pytest tests/test_scorer.py -q` → `47 passed`。
3. 测试计数随代码漂移：README 从 96/40/39 改为 104/48/47（`README.md:24,32,44,74,164,167`）。
   改前先验证「37 条跨仓测试」是真的——把仓库 rsync 到 `/tmp/aleprobe/auditable-llm-eval`（排除 `.git`/`outputs`，
   用 `ln -sfn` 链回 `outputs`）后 `python3 -m pytest tests -q -rs` → `67 passed, 37 skipped`，理由全是
   `mcp-guard checkout not found; set MCP_GUARD_REPO`；本仓内因为 sibling 存在而是 `104 passed`。README 原文的 37 是对的，只是总数过期。

判据与现状：

| 项 | 判据 | 现状 |
|---|---|---|
| 测试 | `pytest tests -q` 全绿 | 104 passed |
| 自检 | `eval/run_cases.py` 20/20；`--selftest` 必须变红 19/20 | 通过（红的是 AE-01，题面注明的期望） |
| 发布门 | `scripts/validate_release.py` OVERALL: PASS | 通过 |
| 报告可复算 | 两个 run 重打分 md5 不变 | 通过（见第 1 节） |
| 文档数字 | README 计数 = 实测计数 | 已同步（104/48/47） |

**未做、也不该只靠人盯的**：README 的测试计数没有任何门守着（我这轮就是手动改的），下一轮加测试又会漂；
列待办（给 `tests/test_demo.py` 加一条「README 声明的数字 == 实际收集到的用例数」的断言，成本约 10 行）。

---

## 待办（按性价比排序）

1. **每条答案只 `_norm` 一次**：`_norm` 在 `score_one` 里被调 4.8 次/条（profile `str.lower` 24,000 次/100 条，
   tottime 0.111 s）。做法：`find_unsupported_claims(out, low=None)` / `classify_runtime(out, low=None)` 增加可选入参，
   `score_one` 统一 lower 一次。收益估 ~1.11 ms/50 条 run，**未实测**；风险低（有 md5 等价性判据）。
2. **summary 增加 `missing_predictions`**（`run()` 292 起）：缺失/多余 id 计数写进 summary，让「不完整 run」不再伪装成低分。
3. **重复 id 告警**：`_load` 后建 dict 前检测重复 id，打一行 stderr。
4. **`_load` 报错带 `path:lineno`**（278 行）：`json.loads` 包一层 `except` 加 `f"{path}:{i}: {e}"`。
5. **空关键词 `['']` 恒真**：`check_must_include_any({'value':['']}, 'anything')` → `(True, "命中: ['']")`，建议判为配置错误。
6. **train/merge 参数化**（≈330 行，见第 2 节）：需要 GPU/权重验证 sha256 一致，本机禁长跑 → 交有卡的会话。
7. **README 计数守卫**（见第 5 节末）。
