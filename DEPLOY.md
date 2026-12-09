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
