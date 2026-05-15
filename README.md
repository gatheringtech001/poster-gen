# poster-gen

**AI 出底版 + PIL 贴真素材** 的海报生成器。复用方案 v5 的全套链路。

## 适用场景
- 需要"AI 设计感" + 必须保留原 logo/二维码/实景照素材像素的海报
- 长篇中文文案（行程表、电话号码、价格）需要精准渲染
- 老年人友好、复古风、中式、现代杂志风都行——风格交给 AI 自由发挥

## 安装依赖
```bash
pip3 install pyyaml pillow numpy scipy
```

## 用法
```bash
export AZURE_FOUNDRY_KEY=<your-key>
python3 poster_gen.py example/config.yaml
```

输出文件位置由 `config.yaml` 的 `output` 决定。中间产物在 `.poster_work/`。

## config.yaml 字段说明

```yaml
size: 1024x1536            # 输出尺寸，gpt-image-2 支持 1024x1024/1024x1536/1536x1024
output: poster.png          # 最终输出路径（相对 yaml 所在目录）

slots:                      # 6 个素材槽位的"期望坐标"（AI 会按此布局留白）
  logo:
    path: assets/logo.png
    box: [60, 50, 240, 230]      # x0,y0,x1,y1
    mode: red_extract             # 模式见下
    bg: [15, 28, 60]              # 槽位背景色（防 magenta 边缘溢出）
  qr:
    path: assets/qr.png
    box: [60, 1196, 340, 1476]
    mode: paste_square
    bg: [255, 255, 255]
  photos:                         # 4 张实景图
    - {path: assets/p1.jpg, box: [201, 769, 503, 939], mode: fit}
    - {path: assets/p2.jpg, box: [522, 769, 829, 939], mode: fit}
    - {path: assets/p3.jpg, box: [201, 952, 503, 1122], mode: fit}
    - {path: assets/p4.jpg, box: [522, 952, 829, 1122], mode: fit}

prompt: |                   # 见下方 prompt 写法
  ...

azure:
  endpoint: https://kevinyan-3867-resource.services.ai.azure.com/openai/deployments/gpt-image-2/images/edits?api-version=2025-04-01-preview
  api_key_env: AZURE_FOUNDRY_KEY
  quality: high             # high / medium / low
```

## 槽位 mode

| mode | 用途 | 行为 |
|---|---|---|
| `fit` | 实景图 | ImageOps.fit 居中裁剪填满 |
| `red_extract` | 黑底红 logo（如印章） | 抠红像素、去黑底、重染统一红 |
| `paste_square` | 二维码 | 正方形精确缩放，**不裁剪**（保扫码可读） |

## prompt 写法（关键）

让 AI **真原创** 而不是抄你心里的范式：

```
A vertical {SIZE} portrait POSTER for {主题/受众}.

CRITICAL LAYOUT — must include these SOLID FLAT MAGENTA (#FF00FF) PLACEHOLDER
RECTANGLES, NO content inside, NO text, NO gradient:
  - 1 magenta SQUARE in the upper-left ~180x180 (logo)
  - 4 magenta RECTANGLES forming a 2x2 grid in the middle ~430x320 each (photos)
  - 1 magenta SQUARE in the lower-left ~280x280 (QR, MUST stay perfectly square
    on white background so QR will scan correctly)

DESIGN STYLE — totally up to you. Surprise me. Use any style appropriate:
retro travel poster, modern editorial, watercolor, flat illustration,
photo-realistic collage, vintage postcard, scrapbook, art-deco, etc.
DO NOT default to {禁词} unless your judgment says it fits.

ELDERLY-FRIENDLY HARD REQUIREMENTS:
  - Very large bold Chinese characters
  - High contrast text
  - Generous line spacing

TEXT TO RENDER (verbatim, do not change a single character):
  ...{所有文案逐字列出}...

OUTPUT REQUIREMENTS:
  - Exactly {SIZE}
  - 6 magenta placeholder rectangles must be SOLID FLAT #FF00FF
  - All listed Chinese text verbatim, large, bold, high-contrast
  - Style is your free choice
```

**禁词列表** = 你不想 AI 默认走的视觉范式。比如这次"无锡采风"做"真原创版"时禁词是：
水墨/亭台/远山/竹影/梅花/鎏金/朱砂红/靛青/卷轴/中式/园林

## 工作原理

1. 按 `slots` 配置画一张占位图（米黄底 + 6 个 #FF00FF 矩形）
2. 把占位图喂给 gpt-image-2 image edit + prompt
3. AI 围绕 magenta 矩形画完整海报（保留矩形位置、自由发挥设计风格、渲染所有文字）
4. numpy + scipy.ndimage 检测输出图里的 magenta 连通块
5. 按"中心点最近邻"算法把检测到的槽位匹配到配置里的位置
6. PIL 贴真素材（QR 先打白底防溢出、logo 抠红、photo 居中裁剪）

## 已知限制

- AI 中文渲染：**短文案准、长文案易翻车**。每段单独留行 + 数字/日期/电话单独成块时最稳
- gpt-image-2 偶尔会无视 magenta 槽位（出现 1-2 次/10 次），重跑即可
- `match_to_config` 用最近邻匹配，如果你的 4 张照片槽位坐标不在 2x2 标准网格里可能错位 → 调 `slots.photos` 顺序
- **素材本身如果含纯 #FF00FF 像素（罕见但可能）→ 槽位检测会误判**。预处理：用 PIL/Photoshop 把素材里的 magenta 像素替换掉（一般不会有，但 logo PNG 边缘抗锯齿、透明 alpha 残留色等极端情况要注意）

## ⚠️ 复用前必读：v3 → v4 → v5 教训史

这套脚本是踩了 4 个坑才走通的。复用前花 30 秒看一遍：

| 版本 | 做法 | 结果 | 教训 |
|---|---|---|---|
| v1/v2 | PIL 纯像素排版（无 AI） | 工程感重，没有设计感 | 排版工具 ≠ 设计师，几何拼接出不来视觉品质 |
| v3 | PIL 改进 + 装饰元素 | 还是 PIL，本质问题没解决 | 在错误方向上反复优化没用 |
| v4 | AI 出底版 + PIL 贴素材，prompt 描述风格（水墨/亭台/远山/鎏金/朱砂红...） | AI 复刻原参考图风格，被甲方质问"为什么和原图一样" | **prompt 写视觉描述 = 让 AI 抄你心里的范式，不是 AI 设计**|
| **v5** | 同 v4 流程，但 prompt 删掉所有视觉描述 + 加禁词清单 | AI 真自由发挥，出完全不同视觉（夕阳复古旅行风），甲方满意 | **真原创要求 prompt 作者主动放手** |

**最大坑：** 工程师写 prompt 时会下意识把"心里的参考图"转写成文字描述，自以为在指导 AI，其实是在让 AI 复刻自己的偏见。

**避坑做法：**
1. prompt 只写：主题（受众/用途）+ 硬约束（文字/槽位/可读性）
2. 明确放权：`DESIGN STYLE — totally up to you. Surprise me.`
3. 用禁词排除已知范式（见下方禁词清单）
4. 多跑 2-3 次取最好的（AI 每次出风格不同，挑感觉对的）

## 🔑 v5 真原创版方法论（关键 know-how）

这是这套工具最值钱的部分。前 4 版我们都翻车了，原因都一样：**给 AI 的 prompt 里描述了视觉元素，等于在让 AI 抄你心里的范式。**

### 失败教训

- v1/v2 PIL 纯排：工程感重，没有设计感
- v3 PIL 改进：还是 PIL，本质问题没解决
- v4 AI + PIL：AI 出底版了，但 prompt 写了"水墨/亭台/远山/竹影/鎏金/朱砂红/靛青/卷轴/中式/园林"等具体视觉描述 → AI 复刻原图风格 → 陛下识破："为什么和原图设计一样？"

### v5 真原创版的关键

**禁词机制** —— 把所有"具体视觉描述词"列入禁词，prompt 里只给：

1. **主题**（受众 + 用途）
2. **硬约束**（文字内容、槽位位置、老年人友好等可量化要求）
3. **明确放权**（"DESIGN STYLE — totally up to you. Surprise me."）

禁词举例（中式风险词）：
```
水墨 / 亭台 / 远山 / 竹影 / 梅花 / 鎏金 / 朱砂红 / 靛青 /
卷轴 / 中式 / 园林 / ink wash / pavilion / pagoda / oriental
```

**结果对比：**
- v4（带视觉描述）：AI 出深靛青鎏金水墨海报（=抄原图）
- v5（禁词 + 自由发挥）：AI 出夕阳暖橙复古旅行海报（=真原创）

### 为什么会这样

GPT-image-2 是个"听话"的模型，你给 prompt 越细，它越往你描述的方向画。**如果你心里已经有一个参考视觉，并不自觉地把它转写成 prompt → AI 100% 复刻 → 你以为是 AI 设计的，其实是你自己设计的。**

真原创要求 **prompt 作者主动放手**：把视觉决策权完全交给 AI，只保留可量化的硬约束。

### 禁词清单（按风险范式分类）

| 风险范式 | 禁词举例 |
|---|---|
| 中式古风 | 水墨/亭台/远山/竹影/梅花/鎏金/朱砂红/靛青/卷轴/园林/ink wash/pavilion/pagoda/oriental |
| 日式 | wabi-sabi/cherry blossom/sakura/ukiyo-e/torii |
| 复古旅行 | retro/vintage/postcard/sunset/silhouette |
| 现代杂志 | editorial/minimalist/grid/sans-serif/swiss |
| 节日红 | 新春/红金/烫金/福字/灯笼/lunar/festive red |

**用法：** 列出你**不希望 AI 默认走**的范式（通常是"原参考图的范式"或"行业默认范式"），加进 prompt：

```
DO NOT default to {禁词列表} unless your judgment strongly says it fits.
```

---

## 复用案例

- 2026-05-15: 聚英传媒"无锡两日采风"老年人友好海报 → `poster_v5.png`
  - 禁词：水墨/亭台/远山/竹影/梅花/鎏金/朱砂红/靛青/卷轴/中式/园林
  - AI 自由发挥结果：夕阳湖景剪影 + 摩天轮 + 暖橙复古旅行海报风
  - 配置：`example/config.yaml`
