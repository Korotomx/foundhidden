# 06: 5D 近似求解器

**What to build:** 新增 `--solver approx`：利用 `[color, sqrt(λ)*position]` 的 5D 平方距离，不物化 16k² 矩阵；GPU Sinkhorn 为主，cupy 缺失或显存不足时自动退 CPU 并 warning。结果必须是完美匹配。12-bit 对拍精确解的目标差距 ≤2%；14-bit 运行 ≤2 分钟。

**Blocked by:** 03, 05

**Status:** done

- [x] 近似结果始终是完美匹配（每个源像素唯一去向）。
- [x] 12-bit 同 λ 下组合目标与精确解差距 ≤2%（GPU/CPU 两条测试路径）。
- [x] 14-bit 基准：23.7s（冷启动）/ 17.4s（热缓存），远低于 2 分钟；MSE 4740.4 vs exact 4737.9。
- [x] GPU 不可用或显存不足时自动 CPU 降级；两条路径都保证完美匹配。
- [x] 精确解仍是默认；`--solver exact` 行为不变。
- [x] `--report-gap` 可对 12-bit 输出 exact 对照差距；生产路径不物化精确解。
- [x] 缓存元数据包含 solver family；approx 结果可复用。
- [x] metrics 记录 solver、backend、iterations、ε、k、unmatched、runtime、objective。
- [x] 新增 4 个近似测试；全量 37 个测试通过。
