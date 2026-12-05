# 03: assignment 缓存与复用

**What to build:** 求解完成后把分配结果和元数据写到输出目录；下次参数完全匹配时直接复用，跳过 LAP。提供 `--save-assignment`、`--load`、`--no-cache`，dry-run 显示缓存状态。

**Blocked by:** 01

**Status:** done

- [x] 默认自动保存到输出目录的 `assignment.npz`，写入是原子的。
- [x] 自动复用前校验 target 内容 hash、crop、bits、size、λ、color-space、solver family。
- [x] 不匹配时自动模式忽略缓存，`--load` 显式加载时明确报错。
- [x] `--no-cache` 同时禁用自动读和写；显式 `--load`/`--save-assignment` 仍生效。
- [x] 物理、帧数、fps、渲染、超采样、编码参数不影响缓存命中。
- [x] 第二次运行 metrics 记录 `cache_hit=true`，LAP 用时可忽略。
- [x] dry-run 输出是否会命中缓存。
- [x] 旧输出文件名和内容保持不变；新增 `final_hash` 便于回归对照。
- [x] 新增 5 个缓存测试；全量 24 个测试通过。
