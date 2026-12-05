# 07: Jesen_Meme 改名与 v2 交付

**What to build:** 把目标全面改名为 Jesen_Meme（沿用现有照片和裁剪框），正式 v2 成片写到新的 `obama_v2` 资产目录，并更新 E06 与 Sight/51。旧 phase1–3 资产保持原名，作为历史基线。

**Blocked by:** 02, 04, 05, 06

**Status:** done

- [x] 目标文件、默认裁剪触发、v2 输出 stem 统一为 Jesen_Meme。
- [x] 旧 Jensen Huang 文件名仍可用于兼容调用（默认裁剪测试覆盖）。
- [x] 14-bit exact master 成片写到 `obama_v2`：MSE 4,737.9，objective 4,883.4，缓存复用 LAP 0 s，180 帧渲染 43 s。
- [x] approx 预览成片存在：14-bit 23.7 s，完美匹配，objective 差距 0.29%。
- [x] E06 和 Sight/51 更新到 Jesen_Meme 与 v2 资产，嵌入链接可解析。
- [x] 旧 phase1–3 资产未被修改。
- [x] 新增 2 个命名兼容测试；全量 39 个测试通过。
