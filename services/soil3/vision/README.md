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

## Issue 95 · 独立采集调度（尚未部署）

在已配置视觉环境的独立进程中，每分钟运行一次
`python -m services.soil3.vision.schedule OBSERVER_DB [EVENTS_JSON]`。
OBSERVER_DB 必须使用单独的可写 SQLite 文件。省略第二个参数时只执行固定采集。
北京时间 08、12、16 点各有十分钟窗口，暂按 08:00 至 18:00 允许采集。
所有成功采集共享十分钟冷却。失败返回非零，在窗口内下次可重试。

事件输入为原子替换的 JSON 数组，每项含稳定 id、带时区的 ISO 时间 at 和 kind。
保留最近七小时事件。boundary 表示进入湿度边界附近，沿用上游区间定义。
pre_pump 必须来自提前发布的意向，仅一分钟有效，可能错过，严禁等待视觉再执行。
water_confirmed 仅使用有反馈的实际浇水事件，分别在两小时和六小时后触发。
禁止用计划或命令代替反馈。当前尚未接入板端事件源。
上线前需核对旧定时器、事件时间及光照，避免重复调度。
