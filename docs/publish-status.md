# 发布状态与自助上传说明

## 〇、当前线上状态：Render 已部署成功（2026-12-01）

**2026-12-01 复核**：`scripts/live_smoke.py` 对 <https://shotplan-demo-lydp.onrender.com>
实测通过——health 200（`provider=mock`、版本 0.11.0）、首页 200、catalog 8 城、
`/api/plan` 200（hard_pass=true、5 段、评分 0.975）、分段计时头齐全。冷启动约 13s，
预热后请求约 0.4–2s；免费档休眠符合预期。


- 地址：<https://shotplan-demo-lydp.onrender.com>
- 提交：`04c77e3`（`main`，CI 全绿后手动 Deploy latest commit）
- 环境：Render Free / Python 3.12.7 / `pip install -e ".[api]"` + `import shotplan.api` 构建期自检
- 实测：`/api/health` 返回 `{"provider":"mock","version":"0.11.0"}`；
  西安 6 小时需求 0.75s 返回 5 段行程、总价 750 元、评分 0.975（`hard_pass=true`），
  中文无乱码；`/styles.css`、`/app.js`、`/api/catalog` 均 200
- 已知特性：免费档 15 分钟无访问会休眠，冷启动 30–60 秒；`provider=mock`，不消耗模型额度

## 一、WorkBuddy 内置发布：当前不可用

连续 5 次尝试，全部失败在同一个位置：

| 次数 | 沙箱节点 | 结果 |
| ---: | --- | --- |
| 1 | `e2b.gz3` | 连接超时 10s |
| 2 | `e2b.ap-beijing` | 连接超时 10s |
| 3 | `e2b.bj7` | 连接超时 10s |
| 4 | `e2b.gz1` | 连接超时 10s |
| 5 | `e2b.gz4` | 连接超时 10s |

错误码：`SITES_UPLOAD_FAILED` / `SANDBOX_DATA_PLANE_REQUEST_FAILED`

判断依据：`*.sandbox.cloudstudio.club` 在公网 DNS 返回「名称不存在」，说明它是平台内部地址；报错里已经出现解析后的 IP，说明卡在 TCP 连接而不是 DNS。换节点、重启客户端、换网络都不改变结果 → **平台侧上传通道问题，不是本机配置问题**。

应用记录已创建：`wbapp_fBGl1iycT44ThE1r0xK5T1`（未部署）。平台恢复后重新发布，会复用这条记录和同一条链接。

## 二、发布包按需生成（不维护第二份源码）

2026-11-26 删除了 `D:\WorkBuddy\projects\shotplan-demo\`：它是主仓库 0.10.1 的整份拷贝，
会随主仓库更新而过期（旧包仍写着 15 条规则、0.9778）。发布时直接使用**当前主仓库**的文件：

| 文件/目录 | 作用 |
| --- | --- |
| `Dockerfile` | 基于 `python:3.12-slim`，非 root 运行，启动 `demo_app.py` |
| `demo_app.py` | 强制 `SHOTPLAN_PROVIDER=mock`，读取 `$PORT`，监听 `0.0.0.0` |
| `src/shotplan/` | 服务端代码 + 内置前端页面 |
| `pyproject.toml` | 依赖声明（`[api]` extra 含 FastAPI/uvicorn） |
| `requirements.lock` | 锁定版本，供需要时使用 |

如果目标平台要求 `README.md` 顶部带元数据（如 Hugging Face Space），发布时临时加上：

```yaml
---
title: Shotplan 旅拍方案 Agent
emoji: 📷
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---
```

不要把这些文件再复制成一个长期存在的目录；需要上传时从主仓库取当前版本，避免出现
「代码已更新、发布包还停在旧版本」的分叉。

## 三、Hugging Face Spaces 上传步骤（免费、无需服务器）

1. 登录 <https://huggingface.co>，右上头像 → **New Space**
2. 填 `shotplan-demo`，**SDK 选 Docker**，Hardware 选 **CPU basic · Free**，可见性选 **Public**，Create
3. 进入 Space → **Files** 标签 → **Add file → Upload files**
4. 从当前主仓库取第二节列出的文件上传（必须保留 `src/` 目录层级）
5. 底部 **Commit changes to main**
6. 等状态从 `Building` 变成 `Running`（约 3–5 分钟）
7. 页面顶部 **App** 标签就是公开链接，形如 `https://<用户名>-shotplan-demo.hf.space`

注意事项：

- 首次构建会 `pip install`，需要几分钟；失败时点 **Logs** 看构建日志。
- 容器内 SQLite 存在临时目录，重启即清空——演示用途，不需要持久化。
- 如果浏览器不支持拖拽整个文件夹，用 **Add file → Upload folder**（Chrome / Edge 支持）。
- git 方式也可行，但有两个前提：Hugging Face 直连不通，必须走 `127.0.0.1:7897`；系统里的 `HTTP_PROXY=127.0.0.1:50306` 是失效端口，会覆盖配置，push 时要显式指定：
  `git -c http.proxy=http://127.0.0.1:7897 -c https.proxy=http://127.0.0.1:7897 push`
- Docker SDK 本身免费，收费的是 Hardware 档位；创建时务必选 **CPU basic · Free**。

## 四、其他可选平台

| 平台 | 前提 | 说明 |
| --- | --- | --- |
| Render | GitHub 账号 | **推荐**。原生 Python 运行时，不需要 Docker，免费档可用 |
| 腾讯云 CloudBase 云托管 | 实名 + 支付方式 | 国内访问快，配置步骤较多，按量计费 |
| 阿里云函数计算 FC | 实名 | 有免费额度，需要改造成函数入口，改动较大 |
| 任意 VPS | 一台服务器 | `docker build -t shotplan . && docker run -p 8000:8000 shotplan` |

### Render 部署步骤（无 Docker）

**最快路径：一键 Blueprint（推荐）**

`render.yaml` 已放在仓库根目录。登录 Render 后直接打开：

<https://render.com/deploy?repo=https://github.com/zhaozilong6666/shotplan>

它会按蓝图创建免费 Web Service，无需手填构建/启动命令。若手动创建，配置为：

| 字段 | 值 |
| --- | --- |
| Name | `shotplan-demo` |
| Language | `Python 3` |
| Branch | `main` |
| Build Command | `pip install -e ".[api]"` |
| Start Command | `python demo_app.py` |
| Health Check Path | `/api/health` |
| Instance Type | **Free** |

`demo_app.py` 会固定 `SHOTPLAN_PROVIDER=mock`，读取 Render 注入的 `$PORT`，不会消耗模型额度。`main` 已包含当前版本，直接部署即可；免费档 15 分钟无访问会休眠，冷启动 30–60 秒属正常。

**需要最新版时：把发布包传到 GitHub**

当前网络下 `git push` 到 GitHub 会 502（代理只放行 `api.github.com`），所以用网页上传：

1. <https://github.com/new> → Repository name 填 `shotplan-demo` → Public → Create
2. 仓库页 → **Add file → Upload files**
3. 从当前主仓库取第二节列出的文件上传（保留 `src/` 层级）
4. Commit changes

**2. Render 建服务**

1. <https://render.com> → 用 GitHub 账号登录
2. **New +** → **Web Service** → 选刚建的 `shotplan-demo` 仓库
3. 填写：
   - Language：`Python 3`
   - Build Command：`pip install -e ".[api]"`
   - Start Command：`python demo_app.py`
   - Instance Type：**Free**
4. 环境变量（可选，但建议加）：`PYTHON_VERSION=3.12`
5. **Create Web Service**，等 3–5 分钟

**3. 拿到链接**

形如 `https://shotplan-demo.onrender.com`。

注意事项：

- 免费档 15 分钟无访问会休眠，下次首次打开要等 30–60 秒冷启动，属正常现象。
- `demo_app.py` 读取平台注入的 `$PORT`，不需要手改端口。
- 容器内 SQLite 放在临时目录，重启即清空——演示用途。

## 五、恢复后的检查清单

- [x] `GET /api/health` 返回 `{"provider": "mock"}`（不是 `openai_compatible`）
- [x] 首页能正常渲染，样式未丢（`/`、`/styles.css`、`/app.js` 均 200）
- [x] 提交一个西安需求，能返回时间轴与评分（见第〇节实测数据）
- [ ] 页面无报错（浏览器 Console）
