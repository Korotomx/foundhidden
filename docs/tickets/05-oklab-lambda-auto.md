# 05: Oklab 与 λ 自动标定

**What to build:** 新增 `--color-space oklab`，以及 `--lambda auto` / `--move-target`。切到 Oklab 时自动求等效 λ，让平均移动量接近 sRGB λ=0.5 的参考值；metrics 补上 RMSE、Oklab 误差和移动分位数。

**Blocked by:** 03

**Status:** done

- [x] sRGB 默认路径的结果与基线一致。
- [x] Oklab 代价路径可完成分配并产出最终图。
- [x] `--lambda auto` 在缩小网格上标定，移动量落在参考值附近（2% 容差）。
- [x] `--move-target` 覆盖参考移动量。
- [x] 缓存元数据包含 color-space；切换后缓存失效。
- [x] metrics 增加 RMSE、Oklab 误差、movement median/p95。
- [x] 新增 5 个色彩/λ 测试；全量 33 个测试通过。
