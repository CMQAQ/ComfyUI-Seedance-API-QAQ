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