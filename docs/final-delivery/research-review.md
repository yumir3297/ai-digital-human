# V3 独立证据复核：导览匹配、证据范围与发布可见性

**结论（2026-12-21）：可作为合成案例的机制验收，不可作为模型、实地检索或游客收益的效果验证。** 最适合交付展示的场景设计是：**同名景点按当前选择限定知识条目；高相似问法不因文字相似就跨景点、讲解对象或场次归到一起；已撤回的知识条目不再从同一数据库检索路径返回。** 这三点分别有组件证据，不是一次从游客输入到最终回答、再到发布复核的端到端演示，也不构成学术首创声明。

## 复跑范围和结果

目标版本 `392c853da84e58e65a85782588ab7c9a88c6e116`。复核开始时 HEAD 为该版本；期间工作区 HEAD 前移至 `44bf26e`，该提交仅改网关清单/扫描渲染文件；对照 `392c853`，本复核涉及的已跟踪后端、测试辅助模块及 `eval` 文件无差异。交付文档和三个证据脚本/JSON 为工作区材料，不把它们归为该提交内容。只使用指定 venv（Darwin arm64、Python 3.13.16；R3 的 SQLAlchemy 2.0.43、aiosqlite 0.22.1）。没有调用供应商、读取真实游客或业务数据、加载模型、下载依赖或连接业务库；R3 只向本进程内存 SQLite 写入三条虚构记录。

| 证据 | 独立复跑观察 | 判定 |
|---|---|---|
| R1 [脚本](evidence/research-guidematch-cases.py) / [逐例](evidence/research-guidematch-cases.json) | `cmp` 退出 0；另外运行 `eval/scripts/guidematch_regression.py`，七个固定样本中，字符串阈值规则命中预设标签 4/7，回归启发式 7/7。预设五个非 reuse 样本中，阈值规则有一次误复用（gm-004），回归启发式零次；另外两处差异 gm-005/006 共享同一复合问句。 | 可复现的是回归启发式结果，不是 GuideMatch 模型或生产调用链成绩。 |
| R2 [脚本](evidence/research-guideloop-ablation.py) / [逐例](evidence/research-guideloop-ablation.json) | `cmp` 退出 0；12 对均符合脚本内预设标签，交换左右输入后完整输出均一致。相对于只看分数的对照，7 对改变决策：三对高分冲突（POI/对象/日期）从 reuse 变 distinct，三对高分缺上下文从 reuse 变 clarify，一对低分缺日期从 distinct 变 clarify；低分缺对象两臂仍为 distinct。 | 单独证明这组守卫在给定分数/阈值下的决策和优先级，不证明泛化准确率、所有输入对称或真实聚类效果。 |
| R3 [脚本](evidence/research-repository-visibility.py) / [逐例](evidence/research-repository-visibility.json) | 运行真实 `RepositoryBackedRAGService`；逐例仅移除 `elapsed_ms_single_run` 后，输出与原 JSON 全部相等。对同一虚构“莲花池”查询，无范围为 `1/r1, 2/r2`，指定甲为 `1/r1`，错指定乙为 `2/r2`；手动撤回甲后，无范围只余 `2/r2`，指定甲为空。 | 可复现的是这条 SQL 路径对选择和已存可见状态的响应，不是检索质量、端到端撤回或性能结论。 |

从仓库根目录运行（`pipefail` 使脚本执行失败不会被管道掩盖）：

```sh
set -o pipefail
export PYTHONDONTWRITEBYTECODE=1
p=/Users/yumir/RuanJianBei/backend/.venv/bin/python
for stem in research-guidematch-cases research-guideloop-ablation; do
  "$p" "docs/final-delivery/evidence/$stem.py" | cmp - "docs/final-delivery/evidence/$stem.json" || exit 1
done
"$p" docs/final-delivery/evidence/research-repository-visibility.py | "$p" -c '
import json, sys
from pathlib import Path
observed = json.load(sys.stdin)
reference = json.loads(Path("docs/final-delivery/evidence/research-repository-visibility.json").read_text())
for payload in (observed, reference):
    for case in payload["cases"]:
        case.pop("elapsed_ms_single_run")
assert observed == reference
'
```

## 独立复核发现与修订条件

1. **R1 混合了多条规则，且文件名和报告措辞容易让人误读为生产模型比较。** `eval/scripts/guidematch_regression.py:23–45` 的两臂虽读取同一批数据，控制臂的 `SequenceMatcher >= 0.72` 不使用 POI、没有 clarify，候选臂同时改变日期处理、加入 POI 及针对复合句/意图的规则。交叉景点 gm-003 两臂本来都是 distinct，不能算作回归候选在该例新增的收益。七条标签是固定的，但测试集与启发式同一提交引入，不能证明标签独立或样本未参与规则设计。R1 证据脚本的 `production_gate_date_decision` 是脚本据辅助函数生成的字段，并非运行完整 gate。独立额外调用 `GuideMatchGate.decide` 的两个早退分支（令任何推理属性访问报错），gm-003 确实为 `distinct`，gm-004 确实为 `clarify`，而 gm-004 的回归预设是 `distinct`。建议把字段改名为 `derived_gate_early_return` 或将两条免推理的实际返回单独存证；把 4/7、7/7 只放在“固定回归样例”下，不称旧生产/新模型对照。
2. **R2 是有效的守卫整组消融，不是当前业务的语义匹配基线。** 固定上下文、人工指定分数及阈值 `0.82`，只比较阈值判定与 `match_pair` 的整组守卫；标签嵌在脚本中，反映预设政策，不能证明独立标注，也不能为每个守卫分别估效或确认澄清成本。实际 `backend/app/repositories/guide_loop.py:48–91` 的观测归簇对同候选/历史对调用 `match_pair(..., 1.0, 0.0)`，跨 POI/对象冲突可拒绝记录，跨日期或缺上下文可分到旁支；不是用 R2 的 `0.82` 或嵌入得分。`matching.py:59–84` 的向量候选函数不在已核查的归簇调用链路。若要声明归簇效果，先加从隔离观测到入库/分簇的合成集成证据，再用独立标注集合度量错合并、漏合并及澄清代价；不要把 R2 的 `clarify` 描述成游客界面呈现了澄清。
3. **R3 的“范围”对照是切换 SQL 选取分支，不是在同一候选集上只加过滤。** `backend/app/services/rag/retriever.py:253–289,302–345` 对无 scope 使用 `ILIKE` 全串匹配，对 `source_entry_id` 直接按 ID 取公开条目；两条分支都检查已发布指针和未撤回。正确指定甲时去掉乙，但错选乙时漏掉甲；“莲花池在哪里”无范围漏检，而对“钟楼”直接限定甲的莲花池条目仍返回 `1/r1`、分数 `0.0`。本例显式传入 `normalized_query=query`，`QueryRewriter` 虽实例化并未执行；`Reranker` 只截取原顺序，SQL 没有显式排序，不能把观察到的顺序或分数当排序质量。当前结果传回的是 `KnowledgeEntry` 投影加 `published_revision_id`，fixture 把投影内容与 revision 内容设为一样；未验证旧正文/新指针不一致、revision 切换、向量片段、缓存或真正发布事务。固定的相关标签预设游客意图是甲，撤回后空相关集合表示“无可公开甲证据”，不是源事实失去相关性，也不应从空集合计算 recall。建议补同文本的发布/未发布/撤回/再发布，至少两版不同正文、不同连接读回，并走实际服务；再测陈旧索引、缓存和最终回答是否抑制旧事实。报告应把 R3 的“使用生产 `QueryRewriter`”改为“实例化但未执行”。
4. **模型开关、路由及缓存本身会混杂比较。** `backend/app/core/config.py:15–17,37–41` 和 `backend/app/api/chat.py:280–283,315–317` 表明 GuideMatch 和 GuideLoop 游客试点默认关闭，所查普通聊天装配还限制在 `development/test`。`qa/faq_path_resolver.py:19–51` 的可选 gate 只拦截已有非精确 FAQ 命中，景点已限定或视觉请求不走该 FAQ 快路，非 reuse 返回 `None`；`guide_loop/publication.py:292–339` 的游客试点先匹配精确触发别名，之后才考虑 gate，向 gate 传入的仅是文本，非 reuse 未必成为面向游客的 clarify。`qa/answer_knowledge_path_resolver.py:58–69` 又会因 gate 对象存在而禁用共享缓存（包括加载失败的 gate）。不能拿两个环境一次 on/off 运行来归因模型质量或时延；未来需固定路由、候选、缓存、模型哈希、设备和阈值，记录模型加载成功、未调用与回退的分母。没有授权模型和独立样本时继续只做功能验证。
5. **E1 要区分配置的总效果与单一机制；代理分数必须与正式门禁隔离。** `evolution/policy.py:81–97,117–154` 中 `scope_mode=append_subject` 会改写检索字符串，也可能构造/收窄 `subject_entry_id`；`qa/pipeline.py:392–399` 都会应用，`rag/chroma_retriever.py:119–130` 的主体 scope 会改走 repository fallback。因此它是一个配置开关但不止一个机制。若测该配置整体效果，逐例记录改写前后、有效 scope、实际后端及回退；若要归因范围守卫，冻结查询字符串和后端，单独操纵范围（必要时另做 query×scope 的成对设计）。还需冻结当前实际规则而非假定默认值、知识/索引版本、模型、top-k、候选预算和缓存。基线 `evolution/evaluator.py:94–145` 用证据非空作召回代理、固定幅度变更，且 `evolution/service.py:156–193` 仍保存其 `passed` 并用作发布前置条件；人工批准并没有把它变成实测。基线版本只能说“有人工批准及代理门禁”，不能说“由真实离线效果验证门禁放行”。待 I2 将代理与正式 gate 断开，并用缺少真实证据时阻止发布的回归验证后，方可重新核签这项工程声明。

## 交付表述边界

- **可写：**“面向同名景点和时效性讲解，系统把景点/讲解对象/日期带入归簇守卫，并在知识检索层约束条目范围和可见性。合成测试显示：给定高相似分仍可阻断跨景点、对象和日期的归并；在数据库路径中指定甲只返回甲，撤回甲后同路径不再返回甲。错选范围也会漏检；固定回归与数据库实验均未调用模型。” 可另写“代码中有草稿基线版本检查、来源复核声明和生效窗口”；`guide_loop/publication.py:56–93,125–159,182–222,324–339` 支持这些条件，但来源字段/复核声明不证明来源本身正确，也没有本轮工作流实测。
- **不可写：**“GuideMatch 准确率 100% 或提升 42.86 个百分点”“实际误复用下降到零”“真实 RAG 召回/引用支持提升”“平均或 p95 降低”“游客满意度、付费/使用行为或成本改善”“动态演化自动学到了更好的策略”“算法/架构首创”。可引用固定样例计数时须同句标注合成数据、控制条件和分母；R3 单次耗时和演化代理增益不可充当收益数字。
- 转为效果声明的最低证据：在另获授权后，用与规则设计集隔离的查询/证据标注测试集（双人复核、分歧仲裁、版本化），与当前实际配置作配对，覆盖误选、同名、多主体、日期、无证据与撤回，保留错误、拒答、澄清和各指标分母及不确定性。日志脱敏/截断只是数据处理，不是授权、匿名证明或金标准；本轮未打开原始工作簿、业务数据或日志，也未独立确认方法报告中的业务数据计数与许可。真实生成质量和用户收益需各自独立验证。
