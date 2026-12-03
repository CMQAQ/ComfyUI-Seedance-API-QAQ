# AGENTS.md — 团队协作与维护规范

本仓库（`ComfyUI-Seedance-API-QAQ`）由团队多人共同维护，所有在本仓库内工作的 AI Agent 必须严格遵守以下规则。

---

## 1. Git 协作红线（必须严格遵守）

1. **严禁破坏性 Git 操作**
   - 禁止执行 `git push --force`、`git push -f`、`git reset --hard`、`git clean -fd` 等会覆盖或销毁历史/他人改动的操作。
   - 禁止修改或重写已推送到远程 `main` 的历史提交（禁止对已推送提交使用 `amend` / `rebase` 后强推）。

2. **严禁泄露 API Key 与本地配置**
   - **绝对禁止提交**任何包含真实凭证的文件或硬编码密钥，包括但不限于：
     - `proxy_config.json`、`docker/config.json`、`.env`、`*.key`
     - 真实火山引擎 API Key、团队网关 `sk-ark-...` Key、TOS `AK/SK`、内网账号密码
   - 不要提交本地备份和临时文件（如 `*的副本*`、`*_副本*`、`*.bak`、`__pycache__/`）。
   - 若需展示配置格式，只能修改不含真实密钥的 `proxy_config.example.json`。

3. **先拉后改，先拉后推**
   - 每次开始修改前，先执行 `git pull` 拉取最新代码，并向用户简报近期更新（如有）。
   - 遇到合并冲突时，**先对比并告知用户双方各改了什么**，等待用户决定保留方案后再合并，严禁擅自丢弃任一方代码。

4. **提交前必检 & 谨慎推送**
   - `git commit` 前必须先查看 `git status` 和 `git diff --cached`，逐项确认无敏感信息、无无关文件、无临时副本。
   - 不要使用盲目的 `git add -A` / `git add .`（改为显式 `git add <具体文件>`）。
   - **新增功能或合入 `main` 时，同步更新 `README.md` 的更新日志（Changelog）**。
   - **保留真实提交者身份**：禁止使用占位名/默认工具邮箱（如 `DeepSeek Harness`）覆盖或伪造用户的 `git user.name` / `user.email`，确保提交正确关联成员的 GitHub 账号。
   - 小改动确认无误后可推送 `main`；较大重构或不确定是否影响同事工作流时，建议新建分支推送并提 Pull Request 审阅后再合入 `main`。

---

## 2. 仓库核心文件索引

| 文件 | 说明 |
| --- | --- |
| `__init__.py` | ComfyUI 插件入口与节点注册 |
| `seedance_api_node.py` | Seedance 2.0 视频生成节点 + 网关配置读取（`proxy_config.json`） |
| `seedance25_api_node.py` | Seedance 2.5 视频生成节点 |
| `seedream_api_node.py` | Seedream 5.0 / 4.x 生图节点 |
| `seedream55_api_node.py` | Seedream 5.5 生图节点 |
| `seedaudio15_api_node.py` | Seed-Audio 1.5 音频生成 / 分轨 / 视频翻配节点 |
| `web/seedream55_dimensions.js` | Seedream 节点动态自定义宽高前端联动脚本 |
| `proxy_config.example.json` | 网关配置示例模板（不含个人 Key） |

---

## 3. 修改后基本自检

- 修改 `.py` 后，运行语法检查：`python3 -m py_compile <修改的.py文件>`
- 修改 `web/*.js` 后，运行语法检查：`node --check web/seedream55_dimensions.js`
- 调整节点输入参数（`INPUT_TYPES`）时，尽量保持与已有 ComfyUI 工作流 JSON 兼容（避免随意改变已有必填项顺序）。
