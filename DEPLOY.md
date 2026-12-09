# 部署说明（Deploy）

把数据分析 Agent 的 Streamlit 网页版放到网上，让别人不用装环境就能试。

> ⚠️ 注意：本任务只写了代码和这份部署文档，**没有做部署本身**：
> 代码没有推送到 GitHub，也没有创建任何云账号。
> 按下面步骤走，就能完成上线。

---

## 方式一：在线部署（推荐，免费）—— Streamlit Community Cloud

### 第 1 步：把代码推到 GitHub（本任务未做）

```bash
cd ~/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent
git add app_streamlit.py requirements.txt DEPLOY.md
git commit -m "Add Streamlit web UI"
git push origin main
```

仓库：`raki-dot/data-analysis-agent`，分支 `main`。

检查清单（推之前确认）：
- ✅ `requirements.txt` 里有 `streamlit>=1.30`（以及 pandas、matplotlib）
- ❌ **绝对不要提交 `.env`**（里面是真实 Key；`.gitignore` 已排除 `.env`，
  提交前可用 `git status` 再看一眼）
- ❌ 代码里不要出现任何真实 Key

### 第 2 步：打开 Streamlit Community Cloud

- 网址：https://share.streamlit.io
- 用 GitHub 账号登录（就是 `raki-dot` 那个账号）。

### 第 3 步：新建应用

点 **New app**，按下面填：

| 项目 | 填什么 |
| --- | --- |
| Repository | `raki-dot/data-analysis-agent` |
| Branch | `main` |
| Main file path | `app_streamlit.py` |

### 第 4 步：配 Key（真 LLM 模式才需要，不配也能用演示模式）

点 **Advanced settings → Secrets**，按下面格式粘贴（把占位符换成真实 Key）：

```toml
ODYFREE_API_KEY = "<redacted>"
ODYFREE_BASE_URL = "https://odyfree.spinsnow.fun/v1"
ODYFREE_MODEL = "gemini-4-hydrogen-原生1M支持工具"
```

- Secrets 只存在 Streamlit 云端，不会进代码仓库。
- 不配 Secrets 也没关系：页面默认勾选“演示模式”，无 Key 也能完整试一遍。
- 想换一家提供方，照 `.env.example` 里 APIHUB / OPENAI / GEMINI 的变量名加就行，
  代码按 ODYFREE > APIHUB > OPENAI > GEMINI 的优先级选。

#### 可选：访问密码（APP_PASSWORD）

想让链接不是谁都能打开，在 Secrets 里再加一行（自己定一个密码，不要用常用密码）：

```toml
APP_PASSWORD = "<redacted>"
```

- 配了：打开页面先输密码，输对才能用；密码只存在云端 Secrets 里，不进代码。
- 不配：页面正常打开，但顶部会明确提示“未设置访问密码，演示模式”，
  任何人打开链接都能用。
- 注意：这只是“一把共享密码”的简单门禁，不是 OAuth、不是多租户、
  不是账号体系；知道密码的人看到的是同一个演示数据，没有按用户隔离的数据库。

#### 可选：成本控制参数

```toml
MAX_QUESTIONS_PER_SESSION = "20"   # 每会话最多问几个问题（默认 20）
PRICE_PER_1K_TOKENS_USD = "0.0005" # 费用估算单价（美元/1000 tokens），不配就不估算
```

其他成本控制是代码里写死的：单次 LLM 调用 `MAX_TOKENS = 1024`、
每轮最多 `MAX_STEPS = 8` 步、每会话两次 LLM 调用至少间隔 5 秒
（见 `config.py`）。

### 第 5 步：点 Deploy

- 首次部署约 1–3 分钟（云端要装依赖）。
- 成功后会得到一个公开链接，例如：
  `https://raki-dot-data-analysis-agent.streamlit.app`
- 把链接发给别人，对方打开就能试：默认演示模式，不用 Key。

### 部署后出问题怎么查

- 点应用右下角 **Manage app → Logs** 看报错日志。
- 常见问题：
  - 依赖装不上 → 检查 `requirements.txt` 是否提交了、版本号是否写对。
  - 真 LLM 模式报 Key 错误 → 检查 Secrets 里的变量名有没有拼错、值有没有多余空格。
  - 页面能打开但点“运行”没反应 → 看 Logs，可能是上游 LLM 接口暂时不可用，
    先勾选演示模式确认页面本身没问题。

---

## 方式二：本地运行

```bash
cd ~/workspace/goals/fresh-graduate-job-search/files/data-analysis-agent
pip install -r requirements.txt
streamlit run app_streamlit.py
```

浏览器打开 http://localhost:8501 即可。

> 如果系统 Python 报 `externally-managed-environment`（PEP 668），
> 用虚拟环境再装：
>
> ```bash
> python3 -m venv --system-site-packages .venv
> .venv/bin/pip install -r requirements.txt
> .venv/bin/streamlit run app_streamlit.py
> ```
>
> 注意：`.venv` 不要提交到 GitHub。

---

## 两种模式对照

| | 演示模式（默认） | 真 LLM 模式 |
| --- | --- | --- |
| 需要 Key | 不需要 | 需要（.env 或 Secrets） |
| 推理 | 内置规则规划器（不是真 LLM） | 真模型 Function Calling |
| 花钱 | 不花钱 | 按上游接口计费 |
| 流程展示 | 完整（Thought / Action / Observation / 图表 / trace 下载） | 完整，同左 |

## 已知限制

- 图表（matplotlib 默认字体）里的中文标签在部分环境下可能显示为方框，
  不影响数字和结论；如需修，见 README 的字体说明。
- 数据是 UCI Online Retail II 真实数据（10,000 行抽样），业务规则文档是示例规则，结论仅供演示。
- Streamlit 页面每次交互都会重新执行脚本，本应用用 `st.session_state`
  保存上次运行结果，不会重复跑 Agent，也不会留下后台进程。
- **免费版 Streamlit Community Cloud 的应用会在一段时间没人访问后休眠
  （sleep），下次有人打开时需要约 30–60 秒唤醒（冷启动，要重新装依赖、
  加载数据和 RAG 索引）。这是免费套餐的平台限制，不是本应用的 bug；
  唤醒后使用完全正常。如果觉得等得久，可以点一次页面、等它加载完再提问。**
- **依赖很重**：`requirements.txt` 里有 sentence-transformers + torch（约 800MB+）
  和 faiss-cpu，Streamlit Cloud 首次部署安装依赖会比较慢，首次 RAG 查询还要
  加载模型（约 30 秒、约 760MB 内存）。如果云端构建失败或内存超限，
  删掉 `requirements.txt` 里的 `sentence-transformers` 和 `faiss-cpu` 两行再部署，
  RAG 会自动退回 TF-IDF + BM25（结果里 `method` 字段会写明），应用本身照常跑。
- **日志与监控**：每次运行写一条结构化 JSON 到服务器上的 `logs/app.log`
  （字段：时间、问题前 100 字、用过的工具、步数、耗时、提供方/模型、
  token 数、成功/失败；不含 Key、不含完整问题）。`logs/` 已加入
  `.gitignore`，不提交；Streamlit Cloud 的文件系统是临时的，应用重启或
  重新部署后日志会丢——如需长期留存，请接外部日志服务。
  本地健康检查：`python app.py --health`（打印 OK + 数据集行数 +
  RAG chunk 数 + LLM 可达性；没 Key 时 LLM 一栏显示 `no key`）。
- **加固边界（这套加固“不是”什么）**：可选密码只是共享密码门禁，
  不是 OAuth、不是多租户、不是账号体系；问题历史与 trace 只隔离在各会话
  的 `st.session_state` 里，没有按用户隔离的数据库；`output/chart.png`
  仍是服务器上的共享文件（页面只展示本会话新生成的图，但旧图文件还在
  磁盘上）；速率限制与问题配额只按浏览器会话算，换个标签页就重置；
  日志在云端重启后会丢失。够演示用，不够当生产服务。
