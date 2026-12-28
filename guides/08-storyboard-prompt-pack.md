# 08｜分镜图提示词 × 视频提示词交付包（Prompt Pack）

> 本手册补齐原仓库「反推规范已写、但缺少机器可校验的交付层」的空白：
> 把逐镜的**首帧图提示词（image prompt）**与**动态视频提示词（video prompt）**写成一份
> `prompt_pack.json`，用 `scripts/prompt_pack.py` 校验时间轴、字段完整性和模型时长限制，
> 再一键渲染成可直接复制到 Muse / Seedance / 可灵 / Veo / 通用模型的中文或英文提示词与生成清单。
>
> 本模块只依赖 Python 3 标准库，不联网、不调用付费 API、不消耗生成额度。

---

## 一、为什么要分两层，而不是「一段话反推全文」

同一个镜头交给模型时有两次生成，输入约束不同：

| 层 | 产物 | 模型拿到什么 | 不能混入什么 |
|---|---|---|---|
| 分镜图（首帧） | `image_prompt.zh/en` | 纯静态画面：景别机位 + 人物/主体固定外观 + 姿态表情 + 环境道具 + 主辅光/色温 + 媒介质感与调色 | 推拉摇移、时间节拍、音效、「然后她……」 |
| 视频脚本（动态） | `video_prompt.zh/en` | 第 0 秒状态 → 带时间码的动作/微表情 → 物理反馈 → 运镜 → 声音/对白 → 约束 | 大段复述首帧已有的服装与背景；字幕、Logo、花字等后期包装 |
| （可选）多镜连生 | `generation_groups` | 一组连续镜头的相对时间码与硬切点 | 把不连续的镜头硬塞进同一段；超过模型单次时长上限 |

**I2V / 首尾帧（FLF2V）原则**：既然首帧图已锁定外观，视频提示词只写「从首帧出发，什么在动、怎么动、镜头怎么动、声音是什么」。
`t2v` 才需要在动态词里补充关键外观锚点。

---

## 二、输入数据 `prompt_pack.json` 最小结构

可直接参考 `examples/prompt-pack-template.json`。核心字段：

```json
{
  "schema_version": 1,
  "project": {
    "title": "片名",
    "source_url": "参考片链接",
    "source_duration": 53.0,
    "aspect_ratio": "16:9",
    "resolution": "2560x1440",
    "source_fps": 30,
    "target_models": ["muse", "seedance", "kling", "veo", "generic"],
    "style_bible_zh": "全片统一画风锁定句",
    "style_bible_en": "global style lock"
  },
  "assets": {
    "characters": [
      {"id": "LEAD", "name": "女主", "bible_zh": "角色锁定词", "bible_en": "character lock"}
    ]
  },
  "shots": [
    {
      "id": "S01", "start": 0.0, "end": 2.0, "dur": 2.0,
      "title": "镜头标题", "mode": "i2v",
      "first_frame": "frames/S01_first.jpg",
      "image_prompt": {"zh": "首帧定妆词", "en": "first-frame prompt"},
      "video_prompt": {"zh": "带时间码的动态词", "en": "timed motion prompt"},
      "negative_prompt": {"zh": "仅给支持独立负面词的平台", "en": "optional"},
      "audio": {"zh": "环境音、拟音、音乐或对白"},
      "dialogue": {"speaker": "女主", "text_zh": "台词原文"},
      "framing_grid": {"女主脸部": "x=55–95%，y=20–90%"},
      "evidence": {"frames": ["frames/S01_first.jpg"], "confidence": "direct"},
      "muse": {
        "logline": "一句话场景",
        "character": "本镜人物锁定词（逐字复用）",
        "setting": "本镜场景锁定词",
        "beats": ["0–0.8秒：……", "0.8–2.0秒：……"],
        "camera": "机位 / 运镜 / 景别 / 禁止的运镜",
        "sound": "声音",
        "dialogue": "对白（可省略）",
        "restrictions": "本镜额外限制（可省略）"
      }
    }
  ],
  "generation_groups": [
    {"id": "G01", "title": "分组标题", "shot_ids": ["S01", "S02"], "target_model": "muse"}
  ]
}
```

- `mode` 只能是 `t2v` / `i2v` / `flf2v`。`i2v` 必须给 `first_frame`，`flf2v` 还必须给 `last_frame`。
- `muse` 是可选块：给了就渲染成六段式（时长画幅 / 人物 / 场景 / 节拍 / 镜头 / 声音 / 限制）；
  不给则把 `video_prompt` 放进节拍位置。
- `model_prompts` 可按目标模型覆盖单镜文案，例如 `{"muse": {"zh": "……"}}`，用于对白口型等特殊镜头。
- `framing_grid` 用百分比坐标记录构图锚点，方便生成后用同一套坐标验收。左右统一按**观看者视角**。
- `evidence.frames` 中存在的本地文件会自动计算 SHA-256，写入清单供溯源；不存在的路径只跳过，不报错。
- `evidence.confidence` 取 `direct / inferred / uncertain / unknown`；`evidence.facts` 写已核对事实，`evidence.uncertainties` 写疑点。`build` 会把它们排成「视觉复核清单.md」，逐镜打勾后才能进入生成。
- 片头片尾有刻意留黑时，在 `project.allow_gaps` 设为 `true`，或命令行加 `--allow-gaps`。
- 各平台时长上限会随版本/入口变化（例如 Muse：`muse-video-prompt-skill` 标注 2026-12-25 实测 Muse Video 2 单条最长 30 秒、20 秒实测成功；`muse-video-replica` 的旧笔记写硬顶 10 秒）。默认表只是保守起点，**以你自己的入口实测为准**，可通过 `project.model_limits` 覆盖，如 `{"muse": 10, "veo": 8}`，无需改代码。

---

## 三、校验规则（`validate` 与 `build` 都会跑）

1. `schema_version` 必须为 `1`；`project.title / source_duration / aspect_ratio` 必填。
2. 镜头 `id` 唯一；`start < end`；`dur` 与 `end-start` 的误差 ≤ 0.06s。
3. 按时间排序后不得重叠；默认必须从 0 连续覆盖到 `source_duration`，误差 ≤ 0.12s。
4. 每镜 `image_prompt` 与 `video_prompt` 的 `zh`、`en` 都不能为空、不能是 `<pending>` / `待填` / `TODO` 等占位符，且不能短于 24 字符。
5. `mode` 合法；`i2v / flf2v` 必须提供首帧（`flf2v` 还要尾帧）。
6. `model_prompts` 的目标只能是 `muse / seedance / kling / veo / generic`。
7. `generation_groups` 里引用的镜头必须存在、顺序连续、不与其他分组重复；分组总时长不得超过其 `target_model` 单次建议上限。
8. 单镜时长超过目标模型上限时给出 `WARN`（不阻断），提醒拆段或改用多镜分组。
9. `image_prompt.zh` 与 `video_prompt.zh` 完全相同的镜头会收到 `WARN`：图/视频两层没有分工。
10. 单镜超过 15 秒时给出 `WARN`：建议按 8–10 秒拆成分析段，并把后续段标 `is_duration_split: true`。该标记只表示**同一连续镜头的分析切分**（multi-shot group 里渲染为「连续过渡」而非「到点硬切」），不是检测到了剪辑点。

错误返回退出码 `2` 且不写半成品；警告不阻断 `build`，会写入 `validation_report.json` 与 `generation_manifest.json`。

---

## 四、模型适配层（渲染时自动加壳）

| 目标 | 渲染语言 | 自动加上的控制信息 | 单镜建议上限 | 说明 |
|---|---|---:|---:|---|
| `muse` | 中文 | `[时长/画幅] … 本镜单独生成`、人物/场景/节拍/镜头/声音/参考图/限制 | 30s | 六段式；节拍时间码显式写满本镜时长，不给时长可能被压成默认短片 |
| `seedance` | 中文 | `@图片1 是本镜首帧`、只继承静态外观、只生成动态、底片纯净 | 15s | 用参考图绑定首帧；多镜连生另见分组 |
| `kling` | 中文 | 首帧图、时长、正面词、独立负面词 | 10s | 负面词单独字段，不要塞进正向提示词 |
| `veo` | 英文 | 时长、画幅、首帧锚定、native audio、clean plate | 8s | 对白与 SFX 作为一等要素写进英文提示词 |
| `generic` | 中英双语 | 模式、时长、画幅、纯净底片 | — | 给未列出的模型手工取用 |

**升级/换模型时只改壳，不改事实**：镜头时间、人物/场景锚点、动作节拍是所有模型共享的事实层。

---

## 五、生成与返修工作流

1. `python scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang zh-CN`：拿到切镜、逐镜三帧与证据。
   > ⚠️ 自动切镜只是**候选**：基于 scene 阈值的检测在快动作、遮挡擦镜处可能误切或漏切。本仓库在 X 的 53s 示例上自动得到 24 段，经逐帧差值峰值与高密帧拼图复核后实为 **22 镜**（20 个硬切 + 1 次衣物擦镜转场，另有 3 处误切、1 处漏切）。写 `prompt_pack.json` 前必须核对切点；`is_duration_split` 也只在确认是同一连续镜头时使用。
2. 按 `guides/01..03` 做视觉审片与事实记录：区分「画面直接可见」「推断」「未知」，不要把猜测写成事实。
3. 为每镜写 `image_prompt`（首帧定妆）与 `video_prompt`（动态脚本），补 `audio` / `dialogue` / `framing_grid` / `muse` 等块。
4. `python scripts/prompt_pack.py validate out/ref/prompt_pack.json`：先把时间轴与字段错误清零。
5. `python scripts/prompt_pack.py build out/ref/prompt_pack.json -o out/ref/prompt_pack`：得到分镜图提示词、各模型视频提示词、多镜分组与生成清单。
   同时产出「视觉复核清单.md」：把每镜已声明事实、疑点与证据帧并排，先复核再生成。
6. 先生成首帧图并逐张目检（身份、构图、文字/时钟、手部、机器人关节、车体结构），确认后再用视频提示词做 I2V。
7. 生成后按同一时间码抽帧对比，只返修偏差镜头的 1–2 个问题句；不要整片重写。

**首帧克制原则**：`image_prompt` 只描述所选时刻真实可见的状态，**不提前写出后续动作的结果**（例如首帧里手还没碰到闹钟，就不要先写「闹钟已被按成 7:00」）；动作和状态变化只放进 `video_prompt` 的时间轴。一个 I2V 生成任务只承载一个真实硬切镜头；要一段生成多镜，必须像 `generation_groups` 那样显式标注硬切时间码，并接受更低可控性。

### 视觉返修对照（只在跑偏时改）

- **人物/服装漂移**：检查是否在视频提示词里又改了角色锚点描述；I2V 时优先重新生成首帧，而不是在动态词里「打架」。
- **镜头乱动**：在 `camera` / `video_prompt` 明确「固定机位，无推拉摇移，禁数字变焦」。
- **时钟/文字不对**：整段删除描述，改为实拍底图叠加或后期合成；不要指望视频模型稳定写对数字。
- **左右手/站位反了**：在 `framing_grid` 和提示词里统一写「以观看者视角为准」。
- **超过时长上限**：用 `generation_groups` 按硬切点拆组，不要将长片硬塞进单次生成。

---

## 六、本模块借鉴并落地的外部方法（来源与许可）

本仓库主体（视频取证、DOSSIER、双语文案蓝图、拼装与 6 重门禁）保持原样；本模块把下列项目的方法做成**可校验的代码与数据契约**，不复制其代码：

| 来源项目 | 星级（2026-12-28） | 许可 | 被吸收的长处 |
|---|---:|---|---|
| [zenstory-ai/drama-skills](https://github.com/zenstory-ai/drama-skills) | 6357 | MIT | 「分镜 / 图片提示词 / 视频提示词」分文件维护；分镜时长与视频时长跨文档一致性校验；首帧提示词只画开场定格 |
| [masonmosen/muse-video-prompt-skill](https://github.com/masonmosen/muse-video-prompt-skill) | 1160 | MIT | Muse 六段式模板；提示词开头必须显式写时长与画幅；>30s 才拆段；用 ffprobe 核对实际时长 |
| [Jasper1277/muse-video-replica](https://github.com/Jasper1277/muse-video-replica) | 211 | MIT | 10% 网格读构图百分比；左右以观看者视角为准；ASCII 参考图文件名；固定机位禁数字变焦 |
| [LunarXuan/video-prompt-reverse](https://github.com/LunarXuan/video-prompt-reverse) | 141 | MIT | T2V / I2V / FLF2V 分流；证据帧 SHA-256 溯源；显式标注推断，拒绝宣称还原「原提示词」 |
| [raojiacui/prompt-lens](https://github.com/raojiacui/prompt-lens) | 760 | MIT | 长镜头细分 8–10s（≤15s）、10/50/90% 抽帧、失败镜头可单独重试的逐镜流水线思路 |
| [dexhunter/seedance2-skill](https://github.com/dexhunter/seedance2-skill) | 4718 | MIT | Seedance 参考素材绑定语法（`@图片1`）与图/视频/音频多模态引用规则 |
| [gnipbao/minimax-h3-video-reverse-skill](https://github.com/gnipbao/minimax-h3-video-reverse-skill) | 372 | MIT | 疑点驱动复核：先全片联系表、疑点升级看原尺寸帧、事实与疑点分开记录；未复核不标「已审」 |

> 所有提示词均为本仓库生成方法的**可编辑草案**；对参考片只能做「基于可观察证据的反推」，不声称获得原作者原始提示词。
