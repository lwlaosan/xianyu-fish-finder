# 闲鱼搜索 + 多模型筛选

一个本地网页工具：输入闲鱼搜索关键词和需求描述，复用已导出的闲鱼登录态 JSON 抓取搜索结果和详情文本，再用 OpenAI-compatible 模型判断是否匹配，最后返回可点击的商品链接。

## 快速开始

1. 安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果需要安装 Playwright 自带 Chromium：

```powershell
.\.venv\Scripts\python.exe -m playwright install chromium
```

本工具也会在 Playwright Chromium 缺失时尝试回退到本机 Chrome/Edge。

2. 复制配置：

```powershell
Copy-Item .env.example .env
```

3. 编辑 `.env`，填入 DeepSeek 或其他 OpenAI-compatible 服务：

```env
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=your_api_key
LLM_MODEL=deepseek-chat
```

如果想强制使用系统浏览器：

```env
BROWSER_CHANNEL=chrome
# 或
BROWSER_CHANNEL=msedge
```

默认使用无头模式，不会打开浏览器窗口。如需调试真实浏览器窗口：

```env
RUN_HEADLESS=false
```

4. 配置闲鱼登录态：

打开页面后，在“登录态”区域选择或粘贴导出的 JSON，点击“保存登录态”。后端会保存到 `state/xianyu_state.json`。

登录态格式兼容 Playwright `storage_state`，也兼容 ai-goofish-monitor Chrome 扩展导出的增强 JSON。也可以手动放置到 `state/xianyu_state.json`。

5. 启动：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

打开 <http://127.0.0.1:8000>。

局域网访问时，先确认 `.env` 里是：

```env
SERVER_HOST=0.0.0.0
SERVER_PORT=8000
```

然后在同一局域网设备访问 `http://这台电脑的内网IP:8000`。如果无法访问，通常需要在 Windows 防火墙允许 Python 或端口 `8000` 入站。

## 从已有 Python 环境安装

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

## 使用说明

- 搜索关键词：用于闲鱼搜索，例如 `三角洲主板被封主板`
- 需求描述：用于模型判断，例如 `我要找明确说明三角洲账号/主板被封、可用于换主板或维修参考的信息，不要普通主板出售`
- 第一版只分析标题、详情文本和结构化字段，不分析图片。
- 如果登录态失效或触发风控，任务会停止并在页面展示原因。
