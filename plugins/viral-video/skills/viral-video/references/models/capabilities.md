# 能力字段与证据

接口参数与参考容量限额（`ModelLimits`）统一由 `viral_video/adapters/models/catalog.py` 作为单一事实源管理；`config/models/evidence.json` 仅维护离线实证任务判断与官方出处，并由 `router.py` 按 `config/models/capability_schema.json` 在边界强校验加载（Sub-tier 3.3 `adapters/models/` 保持零磁盘 I/O）。证据绑定配置名、厂商、通道和具体 ID。已登记候选 ID（`candidates`）复用同通道接口与保守限额（若对应同通道其他档位则自动收紧至该档位物理边界），其文档可通过 `candidate_sources` 查阅，但不会继承主型号的 `tasks` 质量判断。

| 输出 | 如何解读 |
|---|---|
| interface | 当前实现可路由的模态、参考、时长、画幅与分辨率。厂商还可能支持本项目没有实现的参数 |
| limits | 请求组合的额外上限，容量单位为十进制 MB。未列出表示未建模，不意味着无限 |
| tasks | supported 允许作为硬条件；conditional 需要再验证；unknown 缺乏依据；unsupported 当前路径不满足 |
| evidence_scope | official_docs 有厂商资料；cli_contract 有命令依据；cli_default 由工具决定；candidate_docs 为已登记候选型号复用通道契约；declared_external 为外部配置自述；unknown 未匹配到绑定 |
| benchmark | null 表示没有可比较的项目实测。官方示例不能充当通过率 |
| missing / runtime_missing | 前者为请求不兼容项，后者为本机缺失的命令或凭据。二者均需解决 |
| reference_cost | 按本地价表预估，未含未声明的附加服务。未知不可按零成本决策 |

外部 command 的 features 由可信配置提供。声明严格同步前，Agent 须核对服务协议、同版本样片与限制。禁止用虚构的能力标签解锁流程。切换 ID 后若证据不匹配，复杂参考和能力要求会被拦截。纯文生视频基础请求仍需 Agent 复核未知版本。CLI 的 --help 验证参数名称，无法确认线上权限、服务是否退役或效果精度。

参考素材审计使用已解析文件。远程文件不下载，数量参与检查，字节数与时长仅统计可测本地文件。检查请求编码开销、分辨率、格式与来源许可。超限由 Agent 明确删改、切片或重新规划，再次预估。脚本不得偷偷缩短角色样本。
