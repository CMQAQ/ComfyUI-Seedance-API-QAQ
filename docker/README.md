# 自建上传代理服务指南

Seedance 2.0 的视频生成 API 要求参考视频/音频必须是**公网可访问的 URL**，不能传本地文件。因此需要将本地文件先上传到火山引擎 TOS（对象存储），获取公网 URL 后再调用 API。

上传代理服务负责在服务端持有 TOS 凭证，ComfyUI 节点只需将文件发给代理即可，无需暴露任何敏感信息。

## 架构

```
ComfyUI 节点  ---(HTTP + Token)--->  上传代理服务  ---(TOS SDK)--->  火山引擎 TOS
 (无凭证)                           (持有 AK/SK)                   (存储)
```

## 前提条件

你需要拥有：

1. **火山引擎账号**，并开通 TOS（对象存储）服务
2. 一台可以运行 Docker 的服务器（群晖 NAS、云主机、闲置电脑均可）
3. 服务器与使用 ComfyUI 的机器之间网络可达（同一内网最佳）

---

## 第一步：准备火山引擎 TOS

### 1.1 创建 TOS 存储桶

1. 登录 [火山引擎 TOS 控制台](https://console.volcengine.com/tos)
2. 创建存储桶：
   - **桶名称**：自定义，例如 `seedance-temp`
   - **地域**：选择 `cn-beijing`（华北-北京）
   - **访问权限**：选择 **公共读**（生成公网可访问的 URL）
3. 记下桶名称和 endpoint（如 `tos-cn-beijing.volces.com`）

### 1.2 获取 AK/SK

1. 进入 [火山引擎密钥管理](https://console.volcengine.com/iam/keymanage/)
2. 创建新的密钥（Access Key / Secret Key）
3. 记下 AK 和 SK

> 建议创建一个专属子用户，仅授予 TOS 读写权限，不要使用主账号密钥。

---

## 第二步：部署代理服务

### 2.1 准备文件

将本目录（`docker/`）中的以下文件上传到服务器同一目录：

- `server.py` — 代理服务主程序
- `Dockerfile` — Docker 镜像构建文件
- `docker-compose.yml` — Docker Compose 编排文件

### 2.2 创建配置文件

在同一目录下创建 `config.json`：

```json
{
    "tos_endpoint": "tos-cn-beijing.volces.com",
    "tos_bucket": "你的桶名称",
    "tos_ak": "你的AK",
    "tos_sk": "你的SK",
    "proxy_token": "自定义一个密钥字符串，用于鉴权",
    "port": 9527,
    "max_file_size_mb": 200
}
```

字段说明：

| 字段 | 说明 |
|------|------|
| `tos_endpoint` | TOS endpoint，通常是 `tos-cn-beijing.volces.com` |
| `tos_bucket` | 你创建的桶名称 |
| `tos_ak` | 火山引擎 Access Key |
| `tos_sk` | 火山引擎 Secret Key |
| `proxy_token` | 自定义鉴权密钥，ComfyUI 节点侧也需要填相同的值 |
| `port` | 服务监听端口，默认 `9527` |
| `max_file_size_mb` | 单文件大小上限，默认 `200` MB |

### 2.3 构建并启动

**方式 A：Docker Compose（推荐，无需 SSH）**

确保上述 4 个文件（`server.py`、`Dockerfile`、`docker-compose.yml`、`config.json`）在同一目录下。

**群晖 Container Manager：**
1. 打开 Container Manager -> 项目
2. 点击「创建」
3. 项目名称填 `tos-proxy`
4. 路径选择你上传文件的目录（如 `/docker/tos-proxy/`）
5. 来源选择「创建 docker-compose.yml」，确认内容正确
6. 点击「完成」，Container Manager 会自动构建并启动

**通用命令行：**
```bash
cd /你的文件目录
docker-compose up -d --build
```

**方式 B：手动 Docker 命令**

```bash
docker build -t tos-upload-proxy .
docker run -d \
  --name tos-proxy \
  --restart always \
  -p 9527:9527 \
  -v $(pwd)/config.json:/app/config.json:ro \
  tos-upload-proxy
```

### 2.4 验证

浏览器访问 `http://服务器IP:9527/health`，返回 `{"status":"ok"}` 即成功。

---

## 第三步：配置 ComfyUI 节点

在 `ComfyUI-Seedance-API-QAQ` 目录下，复制 `proxy_config.example.json` 为 `proxy_config.json`：

```json
{
    "proxy_url": "http://服务器IP:9527",
    "proxy_token": "和 config.json 中相同的密钥"
}
```

将 `服务器IP` 替换为代理服务的实际 IP 地址。

完成，ComfyUI 节点会自动通过代理上传文件。

---

## 常见问题

### 启动报错 "配置文件不存在"

确保 `config.json` 和 `server.py` 在同一目录下，且 Docker 启动时正确挂载了配置文件。

### 上传报错 "鉴权失败"

检查 ComfyUI 节点的 `proxy_config.json` 中的 `proxy_token` 是否与代理服务 `config.json` 中的一致。

### 上传报错 "TOS 上传失败"

1. 检查 AK/SK 是否正确
2. 检查桶名称和 endpoint 是否匹配
3. 检查桶的访问权限是否为 **公共读**

### 不想用 Docker，可以直接运行吗？

可以。确保安装了 Python 3.8+，然后：

```bash
pip install flask tos
python server.py
```

`config.json` 需要和 `server.py` 在同一目录下。
