# 01: 建立 v2 测试基线与两个包级缝

**What to build:** 把现有精确模式的行为锁进测试，并新增两个包级缝（`solve_assignment`、`simulate`）。这一票不改变任何用户可见行为，只让后续重构有可执行的回归保护。

**Blocked by:** None (can start immediately)

**Status:** done

- [x] `solve_assignment` 缝：3×3 随机代价与暴力枚举最优值一致。
- [x] `solve_assignment` 缝：小 palette 的最终图每个颜色恰好出现一次。
- [x] `simulate` 缝：当前物理下末帧平均距离低于阈值，末段位移不回升。
- [x] CLI golden 回归：16×16 合成目标在 exact + 固定 λ 下的 MSE 和最终图 hash 与基线一致。
- [x] 现有 13 个 CLI 测试全部保留并通过（新增后共 18 个）。
