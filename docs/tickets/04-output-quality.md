# 04: 输出质量选项

**What to build:** Voronoi 渲染默认用满所有核心；新增可选超采样、yuv444p 和 60fps。默认值保持现状，所有质量提升都必须显式开启。

**Blocked by:** 01

**Status:** done

- [x] KD-tree 查询默认 `workers=-1`。
- [x] `--supersample N` 只对 kdtree 生效；N× 画布渲染后降采样，输出尺寸仍为 canvas。
- [x] scipy 后端忽略超采样并给出 warning。
- [x] `--pix-fmt yuv420p|yuv444p` 生效；默认仍是 yuv420p。
- [x] `--fps 60` 能产出 60fps MP4；默认帧数和默认 fps 不变。
- [x] metrics 记录 supersample、pix_fmt、render backend、workers。
- [x] 默认调用的输出与基线一致。
- [x] 新增 4 个输出质量测试；全量 28 个测试通过。
