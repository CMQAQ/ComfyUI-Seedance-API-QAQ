# ComfyUI-Seedance-API-QAQ

[中文](#中文) | [English](#english)

---

<a id="中文"></a>

## 介绍

一个用于 [ComfyUI](https://github.com/comfyanonymous/ComfyUI) 的 **火山引擎 Seedance（2.0 / 2.5 视频生成）与 Seedream（5.0 / 5.5 图像生成）** 插件节点集，支持直连火山方舟官方 API，也支持按 Key 前缀自动分流接入企业内部代理网关。

> **注意**：本插件需要 [火山引擎](https://www.volcengine.com/) 方舟 API Key（或内部网关分配的 `sk-ark-...` 密钥），以及一个文件上传代理服务（用于将 Seedance 本地参考视频/音频上传至公网可访问 URL）。

## 功能特性

- **Seedance 2.0 & 2.5 双独立节点**：
  - **2.0 节点**：保持原有工作流完全兼容，支持 480p / 720p / 1080p / 4k、4~15s、首尾帧及最多 9 图 / 3 视频 / 3 音频
  - **2.5 节点**：支持 **Text / Frames / Reference / Edit / Extend** 五种任务模式，支持 `doubao-seedance-2-5-260628` 旗舰版（480p–4k，4~30s）与 `doubao-seedance-2-5-flash-261115` 快速版（480p / 720p），配合前端脚本实现**动态渐进端口（最多 30 张参考图 / 10 段视频 / 10 段音频）**与提交前本地防呆校验
- **Seedream 5.0 / 4.x & 5.5 双独立生图节点**：
  - **5.0 / 4.x 节点**：支持画面比例自动按像素面积计算 8 对齐宽高、组图（`sequential_image_generation`）、0~10 张动态参考图端口
  - **5.5 节点**：支持 `doubao-seedream-5-5-261028` 官方 1K / 1.5K / 2K 像素预设与自定义宽高动态显隐，原生支持 **透明背景（RGBA + MASK 输出）** 及 0~10 张参考图
- **智能双通道分流（支持团队共用一份 `proxy_config.json`）**：
  - 节点填 `sk-ark-...` → 自动走 `proxy_config.json` 中的团队网关 `api_base_url`
  - 节点填火山原生 Key → 默认直连火山官方 `https://ark.cn-beijing.volces.com`（若配置 `force_gateway: true` 亦可强制走网关审计）
- **原生 ComfyUI 类型与稳定体验**：原生 `IO.VIDEO` / `IO.AUDIO` / `MASK` 支持、全流程 `ProgressBar`、支持 ComfyUI 取消中断、音频提取与尾帧续写输出

## 节点列表

| 节点名称 | 功能 |
|----------|------|
| **Seedance 2.0 API Video Gen** | Seedance 2.0 / 2.0 Fast 视频生成节点（兼容已有 2.0 工作流） |
| **Seedance 2.5 API Video Gen** | Seedance 2.5 / 2.5 Flash 独立节点（5 模式 + 动态 30 图 / 10 视频 / 10 音频 + 4~30s） |
| **Seedance Asset Upload** | 资源预上传节点，上传一次即可在多次生成中复用 URL |
| **Seedream 5.0 / 4.x API Image Gen** | Seedream 5.0 / 4.x 文生图与多图参考编辑节点（动态 10 图 + 组图） |
| **Seedream 5.5 API Image Gen** | Seedream 5.5 独立生图节点（1K / 1.5K / 2K 预设 + 原生透明背景 RGBA / MASK + 动态 10 图） |
| **Seed Audio 1.5 API Audio Gen** | 文生音频、多模态参考、分轨和视频翻配 |

## Seed Audio 1.5 用法

重启 ComfyUI 后搜索 **Seed Audio 1.5 API Audio Gen**（`Volcengine/SeedAudio`）。在方舟开通 `doubao-seed-audio-1-5-261128`。推荐在启动 ComfyUI 的环境中设置 `ARK_API_KEY`，或沿用插件的 `proxy_config.json`；不要在分享的工作流中保存 Key。团队网关须支持同步 `POST /api/v3/contents/generations` 和此模型，并允许足够长的请求超时。节点不自动重试生成请求。

| `mode` | 输入 |
|---|---|
| `text_to_audio` | 只填 `prompt`。例：年轻女性用普通话轻声说道：“天快亮了，我们走吧。”最后留一秒轻微风声。 |
| `reference_to_audio` | `prompt` + 一张图片，或一段视频，或最多六段音频 / 音色。音频和视频可同时参考，图片不能与其他素材混用。`audio_ref_1`–`audio_ref_6` 按端口顺序排列，之后追加 `audio_urls`（每行一个公网 URL、`speaker://` 或 `file://`）。提示词按实际顺序用 `@音频1` 等引用；视频无需写 `@视频`。 |
| `separate_audio` | `source_audio` 或在 `audio_urls` 填一个公网音频 URL，再用 `prompt` 指定拆分方式，例如“人声一轨，背景音乐一轨，音效一轨”。最多返回 6 轨。 |
| `dubbing_video` | `video_url` + `target_language`，清空 `prompt`。中/英文源视频可翻配至 30 种语言。可填目标语言 UTF-8 SRT 的 `subtitle_url`，或在 `glossary` 中逐行填 `原词=译词` / 热词，两者互斥。 |

- 文生和参考生成都要写出**具体台词**；模型不自动补写台词，官方教程注明不支持纯音乐生成。提示词最多 10,000 字符，输出最长 6 分钟；生成时长在提示词里描述，不是独立 API 参数。
- 参考音频为 WAV / MP3，单段 2–30 秒、≤15 MB，合计 ≤180 秒；分轨源音频 2–360 秒、≤90 MB。参考图宽高各 300–6000 px，宽高比 0.4–2.5，单张 ≤10 MB。标准 `Load Audio` / `Load Image` 可直接接本地素材，不需要上传代理。
- 视频可直接连接本地 `ref_video`（自动复用节点 `api_key` 经团队网关上传换公网 URL，无需额外接上传节点），或在 `video_url` 填写公网 `http(s)://` / 已授权的 `tos://`（若单独使用 `Seedance Asset Upload` 节点，也可在其 `api_key` 栏填入成员 `sk-ark-...` 密钥）；不能直接填本地路径。按 API 的输入规格：MP4 / MOV，4–360 秒，360p–1080p、12–60 fps，公网文件 ≤200 MB，TOS 对象 ≤1 GB。远程素材的时长、编码和尺寸由方舟校验。视频翻配可能等待约 10 分钟。
- 节点输出 WAV / MP3 / Ogg Opus（仅 48 kHz）。不提供裸 PCM，因为官方未给出足以可靠解码为 ComfyUI `AUDIO` 的位深与声道规格。分轨和翻配不支持语速、音量或音调调整；输出成品视频时语速需保持 0。
- `audio` 是第一轨，可直接接 `Preview Audio` / `Save Audio`；`audio_tracks` 是按 API 原顺序返回的轨道列表，轨道类型与说明见 `response_json`。音频、可选视频和字幕会下载到 ComfyUI 的 `output/SeedAudio/`，`output_dir` 指向本次目录。`video` 未请求或未返回时为空。签名下载链接有效期 24 小时，分享 `response_json` 前请留意其中的链接。
- `subtitles` 选 `srt`（默认）或 `both` 时，节点从方舟返回的 SRT 提取无时间码台词：成片台词通过 `dialogue_text` 输出，并在本次目录保存为 `dialogue.txt`；自动翻配若有原文字幕，则通过 `source_dialogue_text` 输出并保存为 `dialogue_source.txt`。`none`、仅 `jsonl`、分轨、外部 SRT 翻配或方舟未返回有效 SRT 时，不会用提示词替代台词，也不会生成空 TXT。

参考：[官方教程](https://ark.volcengine.com/region:cn-beijing/docs/seed-audio-1-5) · [音频生成 API](https://ark.volcengine.com/region:cn-beijing/docs/generate-audio-api)

## 安装

### 方式一：ComfyUI Manager（推荐）

在 ComfyUI Manager 中搜索 `Seedance` 安装。

### 方式二：手动安装

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/polaris6668/ComfyUI-Seedance-API-QAQ.git
cd ComfyUI-Seedance-API-QAQ
pip install -r requirements.txt
```

### 依赖

- `requests`
- `opencv-python`（cv2）
- `numpy`
- `Pillow`
- `PyAV`（音频提取，可选）
- `torch`

> 视频上传代理服务还需要 `flask` 和 `tos`（火山引擎 TOS SDK），详见 [docker/README.md](docker/README.md)。

## 快速开始

### 1. 配置文件上传代理

Seedance API 要求参考视频/音频必须是**公网可访问的 URL**，因此需要部署一个文件上传代理服务。详细部署指南见 [docker/README.md](docker/README.md)。

部署完成后，在插件目录下创建 `proxy_config.json`：

```json
{
    "proxy_url": "http://你的代理服务器地址:9527",
    "proxy_token": "你设置的鉴权密钥"
}
```

> `proxy_config.example.json` 为配置模板，复制后修改即可。

<details>
<summary>📁 其他上传方案（点击展开）</summary>

本插件使用 Docker + TOS 代理的方式实现文件上传，这是作者的选择。你也可以自行实现其他方案：

- **火山引擎函数计算（FC）**：无服务器架构，按调用量计费，无需维护服务器
- **Nginx 反向代理 + TOS**：在现有 Nginx 服务上增加上传路由
- **Cloudflare Workers / R2**：利用 Cloudflare 边缘计算，海外访问更快
- **其他对象存储**：阿里云 OSS、腾讯 COS、AWS S3 等，修改 `server.py` 中的 SDK 调用即可
- **内网穿透（frp/ngrok）**：直接暴露 ComfyUI 端口上的上传接口

核心原理：只要提供一个 HTTP 接口，接收文件并返回公网可访问的 URL，就能对接本插件。
</details>

### 2. 获取 API Key

1. 注册 [火山引擎](https://www.volcengine.com/) 账号
2. 开通「方舟」（Ark）平台服务
3. 在 [API Key 管理](https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey) 创建 API Key

### 3. 运行工作流

1. 打开 ComfyUI，加载 `workflows/` 目录下的示例工作流
2. 在 Seedance 节点填入 API Key
3. 连接参考图/视频/音频，点击 Queue Prompt

## 参数说明

### 基础参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `api_key` | STRING | — | 火山引擎 API Key |
| `model_id` | 下拉选择 | doubao-seedance-2-0-260128 | 模型选择 |
| `prompt` | STRING | — | 视频描述提示词（中文≤500字，英文≤1000词） |
| `resolution` | 下拉选择 | 720p | 视频分辨率（480p / 720p） |
| `ratio` | 下拉选择 | adaptive | 视频宽高比（adaptive 表示自动） |
| `duration` | INT | -1 | 视频时长（-1 自动，或 4~15 秒） |
| `seed` | INT | -1 | 随机种子（-1 随机） |
| `generate_audio` | BOOLEAN | false | 是否生成有声视频 |
| `watermark` | BOOLEAN | false | 是否添加水印 |
| `return_last_frame` | BOOLEAN | false | 返回尾帧（用于视频接力续写） |
| `enable_web_search` | BOOLEAN | false | 开启联网搜索 |

### 图片输入（IMAGE 类型）

| 端口 | 说明 |
|------|------|
| `first_frame` | 首帧图，控制视频第一帧画面 |
| `last_frame` | 尾帧图，控制视频最后一帧画面 |
| `ref_image_1` ~ `ref_image_9` | 参考图，提供风格/角色/场景参考 |

> **注意**：首帧/尾帧模式与参考图模式**不可混用**。

### 视频输入（IO.VIDEO 类型）

| 端口 | 说明 |
|------|------|
| `ref_video_1` ~ `ref_video_3` | 参考视频（最多 3 个），用于动作参考/风格迁移 |

参考视频要求：mp4/mov，480p 或 720p，2~15 秒，≤50MB。插件会自动处理不符合要求的视频。

### 音频输入（IO.AUDIO 类型）

| 端口 | 说明 |
|------|------|
| `ref_audio_1` ~ `ref_audio_3` | 参考音频（最多 3 段），不可单独使用，需搭配图片或视频 |

### 输出

| 端口 | 类型 | 说明 |
|------|------|------|
| `video_frames` | IMAGE | 视频所有帧（可接 VHS_VideoCombine 预览） |
| `last_frame_image` | IMAGE | 视频尾帧（需开启 return_last_frame） |
| `video_path` | STRING | 视频本地保存路径 |
| `video` | VIDEO | ComfyUI 原生视频对象（可接 SaveVideo 节点） |
| `audio` | AUDIO | 视频中的音频轨道 |

## 项目结构

```
ComfyUI-Seedance-API-QAQ/
├── __init__.py                     # 节点与前端 web 扩展注册
├── seedance_api_node.py            # Seedance 2.0 节点、资源上传与智能路由核心
├── seedance25_api_node.py          # Seedance 2.5 独立节点（5 模式 + 30/10/10 参考校验）
├── seedream_api_node.py            # Seedream 5.0 / 4.x 生图节点
├── seedream55_api_node.py          # Seedream 5.5 独立生图节点（透明背景 RGBA / MASK）
├── web/                            # ComfyUI 前端扩展脚本
│   ├── seedance25_slots.js         # Seedance 2.5 动态渐进端口（30 图 / 10 视频 / 10 音频）
│   └── seedream55_dimensions.js    # Seedream 5.5 自定义宽高显隐 + 5.0/5.5 动态 10 图端口
├── proxy_config.example.json       # 代理/网关公用配置模板（不含敏感密钥）
├── requirements.txt                # Python 依赖
├── workflows/                      # 示例工作流
│   └── 参考+参考视频_人物跳舞.json
├── docker/                         # TOS 上传代理服务
│   ├── server.py
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── config.example.json
│   └── README.md
```

## 更新日志（Changelog）

### v2.6.0 (2026-12-03)
- **新增 `Seed Audio 1.5 API Audio Gen` 独立节点**（由 [@zone-22](https://github.com/zone-22) 贡献）：
  - 对接火山方舟 `doubao-seed-audio-1-5-261128`（同步接口 `/api/v3/contents/generations`），支持 `text_to_audio`（文生音频）、`reference_to_audio`（图/视频/最多 6 轨音频多模态参考）、`separate_audio`（音频分轨，最多 6 轨）和 `dubbing_video`（30 语种视频翻配、外部 SRT 字幕 / 术语表）；
  - 支持 `wav / mp3 / ogg_opus` 输出、SRT/JSONL 字幕下载与纯台词提取（`dialogue_text` / `source_dialogue_text`），并附带离线单元测试（`tests/test_seedaudio15_api_node.py`）；
  - 新增本地视频直连口 `ref_video`（自动复用节点 `api_key` 经团队网关上传换公网 URL）、兼容解析团队网关 `detail.error` 报错、调整 `proxy_config.json` 与 `ARK_API_KEY` 优先级。
- **内置团队网关默认地址 & 上传鉴权升级**：
  - 内置团队网关默认地址，`sk-ark-...` 成员密钥在工作流节点填入即可自动路由与上传，无需手动创建 `proxy_config.json`（仍支持通过 `proxy_config.json` 覆盖）；
  - `SeedanceAssetUpload` 新增可选 `api_key` 输入框，彻底解决无个人配置文件时上传返回 403 的问题。
- **修复 `Seedream 5.0 / 4.x` 自定义尺寸与 `Seedance 2.0` 默认项**：
  - `SeedreamAPINode` 补齐 `aspect_ratio=custom` 时的 `custom_width` / `custom_height` 动态显隐与像素范围校验，新增 `output_format`；
  - `Seedance2APINode` 对齐 `generate_audio` 默认开启并加入任务轮询中断检测。
- **团队协作规范**：新增 `AGENTS.md` 并加固 `.gitignore`，防止误推密钥、副本文件或破坏性 Git 操作。

### v2.5.0 (2026-12-02)
- **新增 `Seedance 2.5 API Video Gen` 独立节点**：
  - 支持 `doubao-seedance-2-5-260628`（旗舰，480p/720p/1080p/4k，4–30s）与 `doubao-seedance-2-5-flash-261115`（快速版，480p/720p）及 `custom_model_id`；
  - 支持 `Text` / `Frames` / `Reference` / `Edit` / `Extend` 五种模式，自动携带 `omni_reference_task_type` 并内置提交前参数与素材规格防呆校验；
  - 新增前端扩展 `web/seedance25_slots.js`，实现参考图（最多 30 张）/ 参考视频（最多 10 段）/ 参考音频（最多 10 段）动态渐进端口；
  - 支持 ComfyUI 中途取消中断、多图自动 JPEG 压缩防爆体及最长 30 分钟可中断轮询。
- **新增 `Seedream 5.5 API Image Gen` 独立节点 & 升级 `Seedream 5.0 / 4.x` 节点**：
  - 5.5 节点对接 `doubao-seedream-5-5-261028`，支持官方 1K / 1.5K / 2K 像素预设、原生透明背景（`background: transparent`）输出 `image` + `image_for_save (RGBA)` + `mask`；
  - 5.0 / 4.x 节点支持 `aspect_ratio` + `resolution` 按像素面积自动计算 8 对齐尺寸、组图与 `request_nonce` 本地防重扣控制；
  - 新增前端扩展 `web/seedream55_dimensions.js`，支持 5.5 自定义宽高动态显隐及 5.0/5.5 参考图动态渐进端口（最多 10 张）。
- **升级 `Seedance 2.0 API Video Gen` 与智能路由**：
  - 2.0 分辨率补齐 `480p / 720p / 1080p / 4k` 并新增 `custom_model_id`；
  - 全部节点支持共用同一份 `proxy_config.json` 并按 Key 前缀自动分流：`sk-ark-...` 自动走团队网关，火山原生 Key 默认直连火山官方（支持 `force_gateway: true` 强制走网关审计）。

## 致谢

- **初始版本**由 [CMQAQ](https://github.com/CMQAQ) 开发
- **Seed Audio 1.5 节点**由 [zone-22](https://github.com/zone-22) 贡献
- 视频预览功能依赖 [ComfyUI-VideoHelperSuite](https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite)

### 参考 [Comfly](https://github.com/ainewsto/Comfyui_Comfly) 项目 (`nodes/nodes_doubao.py`) 的部分

| 功能 | 本插件对应代码 | Comfly 原始实现 |
|------|---------------|----------------|
| IO.VIDEO → bytes 转换（从 `VideoFromFile` / `BytesIO` / 文件路径提取视频字节） | `_video_input_to_bytes()` | `_doubao_seedance_video_input_to_bytes()` |
| IO.AUDIO → WAV bytes 转换（从 ComfyUI AUDIO dict 提取 waveform 并编码） | `_audio_input_to_bytes()` | `_doubao_seedance_io_file_to_bytes()` |
| Waveform tensor → PCM WAV 编码（将 torch tensor 编码为 WAV 字节流） | `_waveform_to_wav_bytes()` | `_comfy_waveform_to_wav_bytes()` |
| Seedance API content 数组构建结构（image_url / video_url / audio_url + role 字段） | `generate_video()` 中的 content 构建 | `Comfly_Doubao_Seedance2_0.generate_video()` |
| VIDEO 输出使用 `VideoFromFile` 包装（兼容 ComfyUI SaveVideo 节点） | `generate_video()` 末尾 | `Comfly_Doubao_Seedance2_0.generate_video()` 末尾 |

## License

MIT