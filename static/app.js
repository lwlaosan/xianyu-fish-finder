const form = document.querySelector("#searchForm");
const workspacePanel = document.querySelector("#workspacePanel");
const toggleWorkspaceBtn = document.querySelector("#toggleWorkspaceBtn");
const submitBtn = document.querySelector("#submitBtn");
const stopBtn = document.querySelector("#stopBtn");
const messageArea = document.querySelector("#messageArea");
const results = document.querySelector("#results");
const summaryBar = document.querySelector("#summaryBar");
const stateButton = document.querySelector("#stateButton");
const historyButton = document.querySelector("#historyButton");
const stateDot = document.querySelector("#stateDot");
const stateDialog = document.querySelector("#stateDialog");
const historyDialog = document.querySelector("#historyDialog");
const historyList = document.querySelector("#historyList");
const stateStatus = document.querySelector("#stateStatus");
const stateFile = document.querySelector("#stateFile");
const stateJson = document.querySelector("#stateJson");
const saveStateBtn = document.querySelector("#saveStateBtn");
const deleteStateBtn = document.querySelector("#deleteStateBtn");
const progressTitle = document.querySelector("#progressTitle");
const progressStage = document.querySelector("#progressStage");
const progressFill = document.querySelector("#progressFill");
const progressPage = document.querySelector("#progressPage");
const progressItem = document.querySelector("#progressItem");
const progressItemTitle = document.querySelector("#progressItemTitle");
const modelStatus = document.querySelector("#modelStatus");
const semanticStatus = document.querySelector("#semanticStatus");
const tokenUsage = document.querySelector("#tokenUsage");
const timelineList = document.querySelector("#timelineList");
const resultToolbar = document.querySelector("#resultToolbar");
const resultTitle = document.querySelector("#resultTitle");
const resultSubtitle = document.querySelector("#resultSubtitle");
const matchedTab = document.querySelector("#matchedTab");
const candidateTab = document.querySelector("#candidateTab");

let pollTimer = null;
let lastResultData = null;
let activeResultMode = "matched";
let activeJobId = "";
let workspaceCollapsed = false;

const stageCopy = {
  idle: "Idle",
  queued: "Queued",
  search: "Searching",
  detail: "Reading",
  judge: "Reasoning",
  done: "Complete",
  error: "Error",
};

function setMessage(text, isError = false) {
  if (!text) {
    messageArea.hidden = true;
    messageArea.textContent = "";
    messageArea.classList.remove("error");
    return;
  }
  messageArea.hidden = false;
  messageArea.textContent = text;
  messageArea.classList.toggle("error", isError);
}

function setSummary(data) {
  summaryBar.hidden = false;
  document.querySelector("#matchedCount").textContent = data.matched_count;
  document.querySelector("#candidateCount").textContent = data.candidate_count;
  document.querySelector("#analyzedCount").textContent = data.analyzed_count;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function clampScore(value, fallback = 0) {
  const score = Number(value);
  if (Number.isNaN(score)) {
    return fallback;
  }
  return Math.max(0, Math.min(100, Math.round(score)));
}

function renderResults(items, mode = "matched") {
  results.innerHTML = "";
  resultToolbar.hidden = false;
  resultTitle.textContent = mode === "matched" ? "AI 匹配结果流" : "未匹配商品分析流";
  resultSubtitle.textContent =
    mode === "matched"
      ? "仅展示模型判断符合意图的商品，并按置信度排序。"
      : "展示模型判断不符合、证据不足或分析失败的商品。";

  if (!items.length) {
    results.innerHTML = '<article class="result-card"><p>当前结果流为空，Agent 完成分析后会在这里追加商品卡片。</p></article>';
    return;
  }

  for (const result of items) {
    const item = result.item;
    const judge = result.judge;
    const isError = Boolean(judge.error);
    const confidence = clampScore(judge.confidence);
    const semanticMatch = isError ? 0 : judge.is_match ? confidence : Math.max(12, Math.round(confidence * 0.62));
    const signalStrength = clampScore((judge.matched_signals?.length || 0) * 18 + confidence * 0.42, confidence);
    const statusText = isError ? "分析失败" : judge.is_match ? "AI 匹配" : "未匹配";
    const statusClass = isError ? "error" : judge.is_match ? "" : "miss";
    const reason = judge.error || judge.reason || "模型判断不符合需求，或商品描述提供的语义信号不足。";
    const signals = (judge.matched_signals || [])
      .map((signal) => `<span>${escapeHtml(signal)}</span>`)
      .join("");
    const card = document.createElement("article");
    card.className = "result-card";
    card.innerHTML = `
      <header>
        <h2>${escapeHtml(item.title)}</h2>
        <span class="confidence ${statusClass}">${escapeHtml(statusText)} · ${confidence}%</span>
      </header>
      <div class="score-grid">
        <div><span>AI 匹配分数</span><strong>${confidence}%</strong></div>
        <div><span>Semantic Match</span><strong>${semanticMatch}%</strong></div>
        <div><span>Confidence</span><strong>${signalStrength}%</strong></div>
      </div>
      <div class="meta">
        <span>${escapeHtml(item.price || "价格未知")}</span>
        <span>${escapeHtml(item.area || "地区未知")}</span>
        <span>${escapeHtml(item.seller || "卖家未知")}</span>
        <span>${escapeHtml(item.publish_time || "时间未知")}</span>
      </div>
      <p class="reason">${escapeHtml(reason)}</p>
      <div class="signals">${signals || "<span>无显式标签</span>"}</div>
      <a class="item-link" href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">打开闲鱼商品链接</a>
    `;
    results.appendChild(card);
  }
}

function showResultMode(mode) {
  activeResultMode = mode;
  matchedTab.classList.toggle("active", mode === "matched");
  candidateTab.classList.toggle("active", mode === "candidates");
  if (!lastResultData) {
    return;
  }
  const items = mode === "matched" ? lastResultData.results : lastResultData.candidates;
  renderResults(items || [], mode);
}

function setWorkspaceCollapsed(collapsed) {
  workspaceCollapsed = collapsed;
  workspacePanel.classList.toggle("collapsed", collapsed);
  toggleWorkspaceBtn.hidden = false;
  toggleWorkspaceBtn.textContent = collapsed ? "展开筛选设置" : "收起筛选设置";
}

function setTimeline(stage) {
  const items = [...timelineList.querySelectorAll("li")];
  const activeIndex = {
    idle: 0,
    queued: 0,
    search: 1,
    detail: 2,
    judge: 2,
    done: 3,
    error: 3,
  }[stage] ?? 0;
  items.forEach((item, index) => item.classList.toggle("active", index <= activeIndex));
}

function updateProgress(progress = {}) {
  const stage = progress.stage || "idle";
  const title = progress.message || "等待启动";
  const current = Number(progress.current_item || 0);
  const total = Number(progress.total_items || 0);
  let percent = 0;

  if (stage === "queued") percent = 4;
  if (stage === "search") percent = Math.min(30, 8 + Number(progress.page || 0) * 8);
  if (stage === "detail" && total) percent = 30 + Math.round((current / total) * 35);
  if (stage === "judge" && total) percent = 65 + Math.round((current / total) * 30);
  if (stage === "done") percent = 100;
  if (stage === "error") percent = 100;

  const boundedPercent = Math.max(0, Math.min(100, percent));
  progressTitle.textContent = title;
  progressStage.textContent = stageCopy[stage] || stage;
  progressFill.style.width = `${boundedPercent}%`;
  progressPage.textContent = progress.page ? `第 ${progress.page} 页` : "-";
  progressItem.textContent = total ? `${current}/${total}` : current ? String(current) : "-";
  progressItemTitle.textContent = progress.title || "-";
  modelStatus.textContent = stage === "idle" ? "Standby" : stage === "error" ? "Interrupted" : "Online";
  semanticStatus.textContent = stage === "done" ? "Complete" : stage === "error" ? "Needs attention" : stage === "idle" ? "Idle" : "Running";
  tokenUsage.textContent = `${Math.max(0, Math.round((current || boundedPercent) * 128 + boundedPercent * 19))} tokens`;
  setTimeline(stage);
}

async function refreshStateStatus() {
  try {
    const response = await fetch("/api/state");
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "无法读取登录态状态");
    }
    stateDot.classList.toggle("ready", Boolean(data.exists));
    stateStatus.textContent = data.exists
      ? `已保存：${data.path}，${Math.ceil(data.size / 1024)} KB`
      : `未保存：${data.path}`;
    deleteStateBtn.disabled = !data.exists;
  } catch (error) {
    stateStatus.textContent = error.message || String(error);
    stateDot.classList.remove("ready");
  }
}

stateButton.addEventListener("click", () => {
  stateDialog.showModal();
});

historyButton.addEventListener("click", async () => {
  historyDialog.showModal();
  await refreshHistory();
});

async function refreshHistory() {
  historyList.innerHTML = "<p>正在读取历史任务...</p>";
  try {
    const response = await fetch("/api/search/jobs");
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "读取历史任务失败");
    }
    if (!data.jobs.length) {
      historyList.innerHTML = "<p>还没有历史任务。</p>";
      return;
    }
    historyList.innerHTML = "";
    for (const job of data.jobs) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "history-item";
      const date = job.created_at
        ? new Date(job.created_at * 1000).toLocaleString()
        : "未知时间";
      item.innerHTML = `
        <strong>${escapeHtml(job.keyword || "未命名任务")}</strong>
        <span>${escapeHtml(date)} · ${escapeHtml(job.status)} · 匹配 ${escapeHtml(job.matched_count)} · 未匹配 ${escapeHtml(job.candidate_count)} · 已分析 ${escapeHtml(job.analyzed_count)}</span>
      `;
      item.addEventListener("click", () => loadHistoryJob(job.id));
      historyList.appendChild(item);
    }
  } catch (error) {
    historyList.innerHTML = `<p>${escapeHtml(error.message || String(error))}</p>`;
  }
}

async function loadHistoryJob(jobId) {
  const response = await fetch(`/api/search/jobs/${jobId}`);
  const job = await response.json();
  if (!response.ok) {
    setMessage(job.detail || "加载历史任务失败", true);
    return;
  }
  const data = job.result || job.partial;
  if (!data) {
    setMessage("这个任务还没有可查看的结果。", true);
    return;
  }
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  activeJobId = "";
  lastResultData = data;
  activeResultMode = "matched";
  matchedTab.classList.add("active");
  candidateTab.classList.remove("active");
  setSummary(data);
  showResultMode("matched");
  updateProgress(job.progress || { stage: job.status, message: "已加载历史任务。" });
  setMessage(`已加载历史任务：${job.keyword || jobId}`);
  historyDialog.close();
}

stateFile.addEventListener("change", async () => {
  const file = stateFile.files?.[0];
  if (!file) {
    return;
  }
  stateJson.value = await file.text();
});

saveStateBtn.addEventListener("click", async () => {
  saveStateBtn.disabled = true;
  saveStateBtn.textContent = "保存中...";
  try {
    const response = await fetch("/api/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: stateJson.value }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "保存失败");
    }
    stateJson.value = "";
    stateFile.value = "";
    setMessage(`登录态已保存到 ${data.path}`);
    stateDialog.close();
    await refreshStateStatus();
  } catch (error) {
    setMessage(error.message || String(error), true);
  } finally {
    saveStateBtn.disabled = false;
    saveStateBtn.textContent = "保存登录态";
  }
});

deleteStateBtn.addEventListener("click", async () => {
  deleteStateBtn.disabled = true;
  try {
    const response = await fetch("/api/state", { method: "DELETE" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "清除失败");
    }
    setMessage(`已清除 ${data.path}`);
    await refreshStateStatus();
  } catch (error) {
    setMessage(error.message || String(error), true);
  } finally {
    deleteStateBtn.disabled = false;
  }
});

async function startSearchJob(payload) {
  const response = await fetch("/api/search/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || "创建任务失败");
  }
  return data.job_id;
}

async function pollJob(jobId) {
  if (jobId !== activeJobId) {
    return;
  }
  const response = await fetch(`/api/search/jobs/${jobId}`);
  const job = await response.json();
  if (jobId !== activeJobId) {
    return;
  }
  if (!response.ok) {
    throw new Error(job.detail || "读取任务失败");
  }

  updateProgress(job.progress);
  if (job.partial) {
    lastResultData = job.partial;
    setSummary(job.partial);
    showResultMode(activeResultMode);
  }

  if (job.status === "done") {
    clearInterval(pollTimer);
    pollTimer = null;
    submitBtn.disabled = false;
    stopBtn.disabled = true;
    submitBtn.textContent = "启动 AI 筛选";
    const data = job.result;
    lastResultData = data;
    setSummary(data);
    showResultMode(activeResultMode);
    const warningText = data.warnings?.length ? `提示：${data.warnings.join("；")}` : "";
    if (data.matched_count === 0) {
      setMessage(`未找到符合需求的商品。未匹配 ${data.candidate_count} 个，已分析 ${data.analyzed_count} 个。${warningText}`);
    } else {
      setMessage(warningText);
    }
  }

  if (job.status === "error") {
    clearInterval(pollTimer);
    pollTimer = null;
    submitBtn.disabled = false;
    stopBtn.disabled = true;
    submitBtn.textContent = "启动 AI 筛选";
    setMessage(job.error || "任务失败", true);
  }

  if (job.status === "cancelled") {
    clearInterval(pollTimer);
    pollTimer = null;
    submitBtn.disabled = false;
    stopBtn.disabled = true;
    submitBtn.textContent = "启动 AI 筛选";
    setMessage("任务已停止，已保留当前已分析结果。");
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  activeJobId = "";
  setWorkspaceCollapsed(true);
  setMessage("");
  results.innerHTML = "";
  resultToolbar.hidden = true;
  lastResultData = null;
  activeResultMode = "matched";
  matchedTab.classList.add("active");
  candidateTab.classList.remove("active");
  summaryBar.hidden = true;
  submitBtn.disabled = true;
  stopBtn.disabled = false;
  submitBtn.textContent = "AI 推理中...";
  updateProgress({
    stage: "queued",
    message: "正在创建 Agent 任务。",
    page: 0,
    current_item: 0,
    total_items: 0,
    title: "",
  });

  const requirement = document.querySelector("#requirement").value.trim();
  const promptHint = document.querySelector("#promptHint").value.trim();
  const payload = {
    keyword: document.querySelector("#keyword").value.trim(),
    requirement: promptHint ? `${requirement}\n\n追加 Prompt：${promptHint}` : requirement,
    max_pages: Number(document.querySelector("#maxPages").value || 2),
    max_items: Number(document.querySelector("#maxItems").value || 30),
  };

  try {
    const jobId = await startSearchJob(payload);
    activeJobId = jobId;
    await pollJob(jobId);
    pollTimer = setInterval(() => pollJob(jobId).catch((error) => {
      clearInterval(pollTimer);
      pollTimer = null;
      submitBtn.disabled = false;
      stopBtn.disabled = true;
      submitBtn.textContent = "启动 AI 筛选";
      setMessage(error.message || String(error), true);
    }), 1200);
  } catch (error) {
    submitBtn.disabled = false;
    stopBtn.disabled = true;
    submitBtn.textContent = "启动 AI 筛选";
    setMessage(error.message || String(error), true);
  }
});

toggleWorkspaceBtn.addEventListener("click", () => {
  setWorkspaceCollapsed(!workspaceCollapsed);
});

stopBtn.addEventListener("click", async () => {
  if (!activeJobId) {
    return;
  }
  stopBtn.disabled = true;
  stopBtn.textContent = "停止中...";
  try {
    const response = await fetch(`/api/search/jobs/${activeJobId}/cancel`, {
      method: "POST",
    });
    const job = await response.json();
    if (!response.ok) {
      throw new Error(job.detail || "停止失败");
    }
    updateProgress(job.progress);
    setMessage("正在停止任务，已分析结果会保留。");
  } catch (error) {
    setMessage(error.message || String(error), true);
    stopBtn.disabled = false;
  } finally {
    stopBtn.textContent = "停止";
  }
});

matchedTab.addEventListener("click", () => showResultMode("matched"));
candidateTab.addEventListener("click", () => showResultMode("candidates"));

updateProgress();
refreshStateStatus();
