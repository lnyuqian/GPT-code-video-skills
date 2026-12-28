# 示例：X 视频《谁说上班要起床》22 镜提示词包

来源贴文：<https://x.com/e2iwe/status/2137125417576473046>（@e2iwe，2026-12-27，53 秒，Muse）。

本目录只包含**反推得到的分镜图提示词与视频提示词数据**（`prompt_pack.json`），
不包含原视频或其抽帧；需要首帧证据图时，请用 `video_analyzer.py analyze` 从你有权使用的原片本地生成。

```bash
python scripts/prompt_pack.py validate examples/who-says-work-needs-waking-up/prompt_pack.json
python scripts/prompt_pack.py build examples/who-says-work-needs-waking-up/prompt_pack.json -o out/who-says
```

- 22 个镜头：20 个帧差硬切 + 1 次衣物擦镜转场（18.333s 处拆为两镜），总时长 53.000s。
- 8 个多镜连生分组，每组 ≤ 8.634s（按保守 10s 的 Muse 上限编排；如入口支持 30s 可改 `project.model_limits.muse`）。
- 目标模型：Muse Video 2 / Seedance 2.0 / Kling / Veo / 通用。
- 所有提示词是基于可观察证据的**反推草案**，不是原作者提示词；台词来自本地 Whisper large-v3-turbo 转写（未烧录字幕）。
