# ComfyUI-Seedance-API-QAQ

[中文](#中文) | [English](#english)

---

<a id="中文"></a>

## 介绍

一个用于 [ComfyUI](https://github.com/comfyanonymous/ComfyUI) 的 **Seedance 2.0 视频生成** 插件节点，通过火山引擎 API 实现文生视频、图生视频、参考视频风格迁移等功能。

> **注意**：本插件需要 [火山引擎](https://www.volcengine.com/) 的 API Key，以及一个文件上传代理服务（用于将本地视频/音频上传到公网可访问的位置）。

## 功能特性

- **多模态输入**：支持首帧图、尾帧图、最多 9 张参考图、3 个参考视频、3 段参考音频
- **原生 ComfyUI 类型**：视频/音频输入使用 `IO.VIDEO` / `IO.AUDIO` 原生类型，可直接连接其他节点
- **模型下拉选择**：内置常用模型列表，无需手动输入模型 ID
- **进度条反馈**：全流程 `ProgressBar` 进度显示
- **资源预上传**：`SeedanceAssetUpload` 节点支持预上传资源并缓存，避免重复上传
- **视频预处理**：自动检测参考视频分辨率/时长，不符合 API 要求时自动缩放和截断
- **音频提取**：自动从生成视频中提取音频轨道
- **尾帧输出**：支持 API 尾帧返回 + 视频帧兜底，可用于视频接力续写
- **安全设计**：TOS 凭证通过代理服务器隔离，节点侧不持有任何敏感密钥

## 节点列表

| 节点名称 | 功能 |
|----------|------|
| **Seedance 2.0 API Video Gen** | 主生成节点，支持文生视频/图生视频/参考视频等全部模式 |
| **Seedance Asset Upload** | 资源预上传节点，上传一次即可在多次生成中复用 URL |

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
├── __init__.py                  # 节点注册
├── seedance_api_node.py         # 主节点代码
├── proxy_config.example.json    # 代理配置模板
├── requirements.txt             # Python 依赖
├── workflows/                   # 示例工作流
│   └── 参考+参考视频_人物跳舞.json
├── docker/                      # 上传代理服务
│   ├── server.py                # 代理服务主程序
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── config.example.json      # 代理配置模板
│   └── README.md                # 代理服务部署指南
└── web/
    └── js/
        └── seedance_upload.js   # 前端扩展
```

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