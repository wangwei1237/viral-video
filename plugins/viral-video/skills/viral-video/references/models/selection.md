# 逐镜选模

Agent 先读用户限制和预算、当前模式 MODE.md、CAMERA.md、AUDIO.md，再按需查[能力定义](capabilities.md)、[厂商与型号索引](catalog.md)、[音画与运镜](audio_visual.md)和[样片评估](evaluation.md)。仅处理所请求阶段，禁止脚本遍历就绪阶段、换模、自动降级或试投。

## 操作顺序

1. 将每个镜头写成可观察的成功条件。例：近景说话人由 A 切换为 B，镜头随 B 向左横移，结束时产品标签可读。先判断现有采访、真实素材或本地合成是否更可靠。保留来源与权利信息。
2. 在 production_plan.json 的 requirements 中声明不可缺少的接口能力。preferences 记录画面偏好，只供 Agent 比较。不要把复杂运镜写成已验证的服务参数。严格音画约束由场景的 sync 推导。
3. 编译前查配置，编译后按真实引用审计。所有示例复用 SKILL.md 的 R 和 P。

```sh
"$R" "$P" models describe happywan
"$R" "$P" models compare arkcli_video seedance2 mmx_video
"$R" "$P" models audit
"$R" "$P" models match --shot S01-003
```

4. 先读 input_error 和 sync_error，再查 requested、候选 missing、runtime_missing 与证据。候选表包含未获选的适配器，不能据此绕开用户的指定通道。缺失项为空只表明当前本地检查未发现冲突。远程素材、区域、账户额度和真实 CLI 权限需另核。仅显式 models --live 查询远程目录。
5. Agent 在授权范围内选择，比较质量风险、可替代素材、费用与返工预算。需要换模型时显式 select ID PROFILE 后重新编译并复核。auto 按既有优先级找兼容实现，没有创作评分。镜头采用的模型、运行通道、约束、偏好与费用见 estimate 的 decisions。参考费用来自仓库价表，null 代表未知；单独核算审片、配音和税费。
6. 确认实际模型与所需条件后，以相同参数调用 render --plan-id ID。失败后先查原任务。核对 execution_plan.json、日志和产物再给出评估，记录实际返回与预估差异。只有 Agent 能决定是否修改要求、追加样片或再次提交。

```json
{
  "requirements": {"S01-003": ["first_frame"]},
  "preferences": {"S01-003": ["camera_motion", "character_identity"]},
  "models": {"S01-003": "arkcli_video"}
}
```

first_frame 需有合法前驱。只有分镜与适配器都支持的组合才可提交。完整服务优先级见[路由手册](../providers.md)。
