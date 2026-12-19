# Soil3 Vision V1

Vision records appearance facts for configured plant zones. It does not propose
care, call Phase3, publish MQTT, or control an actuator.

A successful zone observation persists one validated `vision.v1` record. A
capture cycle with at least one such record also persists one public
`vision_run.v1` manifest whose `outcomes` preserve every zone status and include
an artifact reference whenever that zone produced a record.
`VisionRunResult.manifest_ref` contains the manifest path and the
SHA-256 of the exact persisted bytes, so callers do not reconstruct Vision's
private directory layout.

Capture failure or a cycle with no validated observation returns no manifest
reference. Consumers must represent that result as unavailable rather than
inventing visual facts. Vision remains non-executing; downstream Trace records
continue to declare `phase3_called=false` and
`physical_actions_performed=false`.

## Issue 95 · soil3 独立视觉调度

正式入口为同目录的 soil3-vision.service。独立观察进程每秒读取决策日志尾部，
每 30 秒读取一次 soil3.csv 尾部和 state.v1。没有写控制状态或调用执行链的权限需求。
视觉结果沿用既有环境和证据目录。调度去重库由 systemd StateDirectory 单独管理。

- 北京时间 08、12、16 点各有十分钟窗口。暂按 08:00 至 18:00 允许采集，
  夜间窗口跳过，不在次日补拍。固定时段不能替代实际图像质量检查。
- emergency graded pulse 或 StyleExperiment 的正秒数计划触发前拍。
  仅响应十秒内的意向，看到下发标志即跳过。日志变化、并发分析或冷却可能漏拍。
  这是尽力提前抓帧，不能保证每张都早于实际开泵。意向不能证明浇水。
- 设备回报汇总窗口中浇水标记为 1 且秒数为正时，从该窗口结束起算 2 和 6 小时。
  正常采样下相对实际动作可能晚约五分钟，窗口内多次动作合并。不能推断出水量。
- 湿度进入 target_low + 1 个百分点以下或 field_capacity - 1 个百分点以上触发。
  这是采集边界，不改变控制阈值。状态超过 20 分钟不用于边界判断。
- 本服务成功后冷却十分钟，失败后退避两分钟。既有反馈采集器独立工作，
  不改它的采集窗口，也不保证跨进程去重。schedule.py 另提供独立 JSON 回放入口，
  会调用真实相机，测试须隔离证据目录。

### 发布及回退

Owner 合并后按 Day 发布。先核对 WorkingDirectory 指向含本次提交的发布目录，
两个 EnvironmentFile 和 ReadWritePaths 与板端一致。运行 systemd-analyze verify
检查单元，安装至 /etc/systemd/system 后执行 systemctl daemon-reload 和
systemctl enable --now soil3-vision.service。检查 systemctl is-active、journalctl
及下一窗口新生成的 records 和 frames。回退用 systemctl disable --now soil3-vision.service，
保留证据和去重库，不停用反馈采集器。

### 2026-12-19 openEuler 隔离验收

板端 Python 3.9.9。直接抓帧和历史意向回放驱动的实时抓帧均返回 success，
记录 b8b679f5-9cf9-406c-b1c4-8a05b244b200 和 19e1d0ad-9d8e-4a48-b054-59d3090379b9。
按日志时间 13:01:24 回放意向，13:03:52 设备回报在 15:04 命中两小时窗口。
实际夜间运行 idle，重复回放 duplicate。隔离 systemd 进程 active，独立库创建后停止。
未启用生产服务，未观察自然发生的白天完整浇水周期。回放时钟不代表照片拍摄时间。
