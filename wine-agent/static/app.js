"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
const state = { mode: "agent", busy: false, history: [], config: null, catalog: null, catalogType: "classes", status: null, configLoad: 0, requestId: 0 };
const catalogNames = { classes: "类", object_properties: "对象属性", data_properties: "数据属性" };
const columnLabels = { wine_name: "酒款名称", name: "名称", winery_name: "酒庄", vintage_year: "年份", retail_price_cny: "价格（元）", stock_bottles: "库存（瓶）", color: "颜色", color_code: "颜色", body: "酒体", body_code: "酒体", sugar: "甜度", sugar_code: "甜度", alcohol_percent: "酒精度（%）", id: "ID", wine_id: "酒款 ID", ontology_iri: "本体 IRI", region_name: "产区", country_name: "国家", food_name: "搭配菜品", grape_names: "葡萄品种", grapes: "葡萄品种", regions: "产区", inferred_classes: "推理分类", count: "数量", entity_key: "对象标识", data_status: "资料状态" };
const columnPriority = ["wine_name", "winery_name", "vintage_year", "retail_price_cny", "stock_bottles", "color", "color_code", "body", "body_code", "sugar", "sugar_code", "alcohol_percent", "region_name", "food_name"];
const enumLabels = { Red: "红色", White: "白色", Rose: "桃红色", Full: "饱满", Medium: "中等", Light: "轻盈", Dry: "干型", OffDry: "半干型", Sweet: "甜型", complete: "完整", incomplete: "资料不全" };
const enumColumns = new Set(["color", "color_code", "body", "body_code", "sugar", "sugar_code", "data_status"]);

function el(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined && text !== null) item.textContent = String(text);
  return item;
}

function formatValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value, null, 2);
  return String(value);
}

function errorText(value) {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(item => item.msg || formatValue(item)).join("；");
  return value ? formatValue(value) : "请求失败，请稍后重试。";
}

async function api(path, payload, options = {}) {
  const init = { method: payload === undefined ? "GET" : "POST", headers: { Accept: "application/json" }, ...options };
  if (payload !== undefined) {
    init.headers = { ...init.headers, "Content-Type": "application/json", "X-Wine-Agent": "1" };
    init.body = JSON.stringify(payload);
  }
  let response;
  try { response = await fetch(path, init); }
  catch (error) { throw new Error("无法连接本机服务，请确认服务仍在运行后重试。"); }
  let data;
  try { data = await response.json(); }
  catch (error) { throw new Error("服务返回了无法识别的响应，请检查本机服务日志。"); }
  if (!response.ok) throw new Error(errorText(data.detail || data.message || data.error));
  return data;
}

let toastTimer;
function toast(message) {
  $("#toast").textContent = message;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 4500);
}

function selectTab(tab, updateHash = true) {
  const safeTab = ["chat", "ontology", "settings"].includes(tab) ? tab : "chat";
  $$(".tab-panel").forEach(panel => { panel.hidden = panel.id !== `tab-${safeTab}`; });
  $$(".nav-button").forEach(button => {
    const active = button.dataset.tab === safeTab;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  });
  if (updateHash && window.location.hash !== `#${safeTab}`) window.history.replaceState(null, "", `#${safeTab}`);
  if (safeTab === "ontology" && !state.catalog) loadOntology();
}

function setPill(id, text, status) {
  const node = $(id);
  node.replaceChildren(el("i"), document.createTextNode(text));
  node.classList.remove("ok", "warn", "error");
  if (status) node.classList.add(status);
}

async function refreshStatus(silent = false) {
  const refreshButton = $("#refresh-status");
  refreshButton.disabled = true;
  try {
    const result = await api("/api/status");
    state.status = result;
    const db = result.database || {};
    const ontology = result.ontology || {};
    const model = result.model || {};
    setPill("#database-status", db.ok ? "MySQL · 已连接" : "MySQL · 未连接", db.ok ? "ok" : "error");
    setPill("#ontology-status", ontology.ok ? "HermiT · 已就绪" : "本体推理 · 准备中", ontology.ok ? "ok" : "warn");
    $("#ontology-status").title = ontology.message || "本体加载及推理器状态";
    $("#database-status").title = db.message || "本机数据库 winetestdb";
    setPill("#model-status", model.configured ? `模型 · ${model.model || "已配置"}` : "模型 · 待配置", model.configured ? "ok" : "warn");
    renderSummary();
    renderDatabaseTables();
  } catch (error) {
    setPill("#database-status", "本机服务 · 无法连接", "error");
    setPill("#ontology-status", "本体推理 · 未知", "warn");
    setPill("#model-status", "模型 · 未知", "warn");
    if (!silent) toast(error.message);
  } finally { refreshButton.disabled = false; }
}

function setMode(mode) {
  state.mode = mode === "demo" ? "demo" : "agent";
  $$(".mode-button").forEach(button => {
    const active = button.dataset.mode === state.mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  $("#mode-note").textContent = state.mode === "demo"
    ? "固定示例直接调用本体与数据库服务，不使用大模型。点击示例即可验证链路。"
    : "使用你配置的模型理解问题，并调用本体与数据库工具。";
  $("#question").placeholder = state.mode === "demo"
    ? "此模式用于固定示例验证，建议点击上方示例。自由提问请切换模型智能问答。"
    : "例如：找出法国产的饱满酒体红酒，价格低于 300 元，库存至少 100 瓶。";
}

function setBusy(busy) {
  state.busy = busy;
  $("#busy-state").hidden = !busy;
  $("#send-button").disabled = busy;
  $("#clear-chat").disabled = busy;
  $$(".sample-button,.mode-button").forEach(button => { button.disabled = busy; });
  $("#question").disabled = busy;
}

function scrollChat() {
  requestAnimationFrame(() => { $("#chat-area").scrollTop = $("#chat-area").scrollHeight; });
}

function addMessage(role, content, isError = false) {
  $("#chat-welcome").hidden = true;
  const message = el("article", `message ${role}${isError ? " error" : ""}`);
  const label = el("div", "message-label", role === "user" ? "你" : "WINE · 本体数据助手");
  message.append(label, el("div", "message-text", content));
  $("#messages").append(message);
  scrollChat();
  return message;
}

function buildTable(rows) {
  const wrapper = el("div", "table-wrap");
  const table = el("table");
  const columns = [...new Set(rows.flatMap(row => Object.keys(row || {})))];
  columns.sort((a, b) => {
    const ai = columnPriority.indexOf(a), bi = columnPriority.indexOf(b);
    return (ai === -1 ? 100 : ai) - (bi === -1 ? 100 : bi);
  });
  const head = el("thead"), header = el("tr");
  columns.forEach(column => header.append(el("th", "", columnLabels[column] || column)));
  head.append(header);
  const body = el("tbody");
  rows.slice(0, 50).forEach(row => {
    const tr = el("tr");
    columns.forEach(column => {
      const value = formatValue(row[column]);
      const display = enumColumns.has(column) ? enumLabels[value] || value : value;
      const td = el("td", "", display);
      td.title = value;
      tr.append(td);
    });
    body.append(tr);
  });
  table.append(head, body); wrapper.append(table);
  return wrapper;
}

function renderTrace(result) {
  $("#trace-placeholder").hidden = true;
  $("#trace-result").hidden = false;
  const meta = [];
  if (result.query_id) meta.push(`查询编号：${result.query_id}`);
  if (result.model) meta.push(`模型：${formatValue(result.model)}`);
  if (result.total !== undefined) meta.push(`匹配记录：${result.total} 条`);
  $("#query-meta").textContent = meta.join("\n") || "本次调用已完成";
  $("#query-meta").style.whiteSpace = "pre-wrap";
  $("#trace-list").replaceChildren();
  const trace = Array.isArray(result.trace) ? result.trace : [];
  if (!trace.length) $("#trace-list").append(el("p", "empty-state", "服务本次未返回过程记录。"));
  trace.forEach((entry, index) => {
    const detail = el("details", "trace-entry");
    const item = typeof entry === "object" && entry !== null ? entry : { title: String(entry) };
    const step = String(item.step || index + 1);
    detail.append(el("summary", "", `${step.padStart(2, "0")} · ${item.title || item.name || "执行步骤"}`));
    let value = item.details !== undefined ? item.details : item;
    detail.append(el("pre", "", formatValue(value)));
    $("#trace-list").append(detail);
  });
}

function renderAnswer(result) {
  const message = addMessage("assistant", result.answer || "查询已完成。请查看以下数据和查询依据。");
  const rows = Array.isArray(result.rows) ? result.rows : [];
  const meta = el("div", "message-result-meta");
  if (result.total !== undefined || rows.length) {
    const total = result.total === undefined ? rows.length : result.total;
    meta.append(el("span", "", `匹配 ${total} 条 · 当前展示 ${Math.min(rows.length, 50)} 条`));
  }
  const traceButton = el("button", "text-button", "查看查询依据");
  traceButton.type = "button";
  traceButton.addEventListener("click", () => {
    renderTrace(result);
    $(".evidence-sidebar").scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  meta.append(traceButton);
  message.append(meta);
  if (rows.length) message.append(buildTable(rows));
  renderTrace(result);
  scrollChat();
}

async function sendQuestion(question, demo) {
  const text = question.trim();
  if (!text || state.busy) return;
  if (state.mode === "demo" && !demo) {
    toast("无需 Key 模式请点击固定示例。自由提问需要先配置模型。");
    return;
  }
  if (state.mode === "agent" && state.status && !state.status.model?.configured) {
    toast("请先保存模型配置，或切换“无需 Key · 链路验证”运行示例。");
    selectTab("settings");
    return;
  }
  setBusy(true);
  addMessage("user", text);
  $("#question").value = "";
  const requestId = ++state.requestId;
  try {
    const result = state.mode === "demo" && demo
      ? await api("/api/query", { demo })
      : await api("/api/chat", { message: text, history: state.history.slice(-12), mode: state.mode });
    if (requestId !== state.requestId) return;
    renderAnswer(result);
    state.history.push({ role: "user", content: text }, { role: "assistant", content: result.answer || "查询已完成。" });
    if (state.history.length > 16) state.history = state.history.slice(-16);
  } catch (error) {
    addMessage("assistant", error.message, true);
  } finally {
    setBusy(false);
    $("#question").focus();
  }
}

function renderSummary() {
  const ontology = state.status?.ontology || {};
  const db = state.status?.database || {};
  const classes = state.catalog?.classes;
  const classCount = Array.isArray(classes) ? classes.length : (ontology.classes ?? "—");
  const objects = state.catalog?.object_properties;
  const data = state.catalog?.data_properties;
  const totalRows = typeof db.rows === "number" ? db.rows.toLocaleString("zh-CN") : (db.total_rows || "—");
  const items = [
    ["本体中的类", classCount, "WineLearning.owl"],
    ["对象 / 数据属性", `${Array.isArray(objects) ? objects.length : "—"} / ${Array.isArray(data) ? data.length : "—"}`, "业务关系与字段定义"],
    ["葡萄酒记录", totalRows, "winetestdb.wines · 模拟业务数据"],
    ["本体版本指纹", ontology.hash ? String(ontology.hash).slice(0, 10) : "—", "用于追踪本次加载的 OWL 文件"]
  ];
  $("#ontology-summary").replaceChildren();
  items.forEach(([label, value, hint]) => {
    const card = el("div", "summary-card");
    card.append(el("div", "summary-label", label), el("div", "summary-value", value), el("div", "summary-hint", hint));
    $("#ontology-summary").append(card);
  });
}

function renderDatabaseTables() {
  const database = state.status?.database || {};
  let tables = database.tables;
  if (typeof tables === "number") {
    $("#database-tables").replaceChildren(el("p", "empty-state", `数据库包含 ${tables} 张表，当前有 ${database.rows ?? "—"} 款葡萄酒。服务使用只读快照加载酒款、酒庄、产区、葡萄、菜品及其关联。`));
    return;
  }
  if (tables && !Array.isArray(tables) && typeof tables === "object") tables = Object.entries(tables).map(([name, rows]) => ({ name, rows }));
  $("#database-tables").replaceChildren();
  if (!Array.isArray(tables) || !tables.length) {
    $("#database-tables").append(el("p", "empty-state", database.ok ? "数据库连接正常。服务未返回分表统计。" : (database.message || "等待数据库连接信息…")));
    return;
  }
  const grid = el("div", "database-table-grid");
  tables.forEach(table => {
    const data = typeof table === "string" ? { name: table } : table;
    const chip = el("div", "table-chip");
    chip.append(el("span", "", data.name || data.table || data.table_name || "数据表"), el("strong", "", data.rows ?? data.count ?? data.row_count ?? ""));
    grid.append(chip);
  });
  $("#database-tables").append(grid);
}

async function loadOntology() {
  $("#refresh-ontology").disabled = true;
  try {
    state.catalog = await api("/api/ontology");
    $("#classes-count").textContent = (state.catalog.classes || []).length;
    $("#object-count").textContent = (state.catalog.object_properties || []).length;
    $("#data-count").textContent = (state.catalog.data_properties || []).length;
    renderSummary();
    renderCatalog();
  } catch (error) {
    $("#catalog-list").replaceChildren(el("p", "empty-state", error.message));
  } finally { $("#refresh-ontology").disabled = false; }
}

function renderCatalog() {
  $("#catalog-heading").textContent = catalogNames[state.catalogType];
  $$(".catalog-button").forEach(button => button.classList.toggle("active", button.dataset.catalog === state.catalogType));
  const search = $("#catalog-search").value.trim().toLowerCase();
  const entries = (state.catalog?.[state.catalogType] || []).filter(item => JSON.stringify(item).toLowerCase().includes(search));
  $("#catalog-list").replaceChildren();
  if (!entries.length) $("#catalog-list").append(el("p", "empty-state", "没有找到符合条件的定义。"));
  entries.forEach(entry => {
    const item = typeof entry === "string" ? { name: entry } : entry;
    const card = el("article", "catalog-card");
    const name = item.name || item.id || item.iri || "未命名";
    card.append(el("h3", "", name));
    if (item.label && item.label !== name) card.append(el("div", "entity-label", formatValue(item.label)));
    if (item.chinese_name || item.chineseName) card.append(el("div", "entity-label", item.chinese_name || item.chineseName));
    if (item.comment || item.description) card.append(el("p", "", formatValue(item.comment || item.description)));
    const definition = item.definition || item.definitions || item.equivalent_to || item.axioms;
    if (definition && (!Array.isArray(definition) || definition.length)) card.append(el("pre", "", Array.isArray(definition) ? definition.join("\n") : formatValue(definition)));
    const metadata = [];
    const compact = value => Array.isArray(value) ? value.join("；") : formatValue(value);
    if (item.domain || item.domains?.length) metadata.push(`Domain：${compact(item.domain || item.domains)}`);
    if (item.range || item.ranges?.length) metadata.push(`Range：${compact(item.range || item.ranges)}`);
    if (item.inverse || item.inverse_of || item.inverses?.length) metadata.push(`反向关系：${compact(item.inverse || item.inverse_of || item.inverses)}`);
    if (item.superclasses?.length) metadata.push(`父类 / 约束：${compact(item.superclasses)}`);
    if (item.functional) metadata.push("特性：函数属性（Functional）");
    if (item.transitive) metadata.push("特性：传递属性（Transitive）");
    if (item.characteristics) metadata.push(`特性：${formatValue(item.characteristics)}`);
    if (metadata.length) card.append(el("pre", "", metadata.join("\n")));
    $("#catalog-list").append(card);
  });
}

function configMessage(message, kind = "info") {
  const box = $("#config-message");
  box.textContent = message;
  box.className = `inline-message ${kind}`;
  box.hidden = !message;
}

function populateModels(models) {
  $("#model-options").replaceChildren();
  [...new Set(models)].forEach(value => {
    const option = document.createElement("option");
    option.value = typeof value === "string" ? value : value.id || value.name || "";
    if (option.value) $("#model-options").append(option);
  });
}

function applyConfig(config) {
  state.config = config;
  const providers = Array.isArray(config.providers) ? config.providers : [];
  if (providers.length) {
    $("#provider").replaceChildren();
    providers.forEach(provider => {
      const option = el("option", "", provider.name);
      option.value = provider.id;
      $("#provider").append(option);
    });
  }
  $("#provider").value = config.provider || "qwen";
  $("#base-url").value = config.base_url || "";
  $("#model-name").value = config.model || "";
  $("#api-key").value = "";
  $("#api-key").type = "password";
  $("#toggle-key").textContent = "显示";
  $("#toggle-key").setAttribute("aria-label", "显示 API Key");
  $("#api-key").placeholder = config.has_api_key ? "已保存，留空表示保留当前服务的 Key" : "输入你的 API Key";
  $("#key-status").textContent = config.has_api_key ? "已保存在本机" : "尚未保存";
  $("#key-status").classList.toggle("saved", Boolean(config.has_api_key));
  $("#delete-key").disabled = !config.has_api_key;
  $("#thinking").value = typeof config.thinking === "boolean" ? (config.thinking ? "enabled" : "disabled") : (config.thinking || "auto");
  $("#max-tokens").value = config.max_tokens || 8192;
  const provider = providers.find(item => item.id === config.provider);
  populateModels(provider?.models || []);
  const help = $("#provider-help");
  const helpUrl = provider?.help_url || "";
  help.hidden = !/^https?:\/\//.test(helpUrl);
  if (!help.hidden) help.href = helpUrl;
}

async function loadConfig(provider) {
  const load = ++state.configLoad;
  try {
    const config = await api(`/api/config${provider ? `?provider=${encodeURIComponent(provider)}` : ""}`);
    if (load === state.configLoad) applyConfig(config);
  } catch (error) { configMessage(error.message, "error"); }
}

function configPayload() {
  return {
    provider: $("#provider").value,
    base_url: $("#base-url").value.trim(),
    model: $("#model-name").value.trim(),
    api_key: $("#api-key").value.trim(),
    thinking: $("#thinking").value,
    max_tokens: Number($("#max-tokens").value) || 8192,
    clear_key: false
  };
}

let configBusy = false;
async function configAction(kind) {
  if (configBusy) return;
  if (kind !== "models" && !$("#config-form").reportValidity()) return;
  if (kind === "clear" && !window.confirm("删除当前模型服务保存在本机的 API Key？其他服务的配置会保留。")) return;
  configBusy = true;
  const controls = $$("#config-form button, #config-form input, #config-form select");
  const payload = configPayload();
  controls.forEach(button => { button.disabled = true; });
  configMessage(kind === "test" ? "正在向所选模型发送一次简短测试请求…" : kind === "models" ? "正在读取服务商返回的模型列表…" : "正在保存本机配置…");
  try {
    if (kind === "save" || kind === "clear") {
      if (kind === "clear") { payload.clear_key = true; payload.api_key = ""; }
      const result = await api("/api/config", payload);
      if (result.provider) applyConfig(result); else await loadConfig(payload.provider);
      configMessage(kind === "clear" ? "当前服务的 API Key 已删除。" : "配置已保存在本机。可测试连接，或回到智能问答开始使用。", "success");
      await refreshStatus(true);
    } else if (kind === "test") {
      const result = await api("/api/model/test", payload);
      configMessage(result.message || (result.ok ? "模型连接成功。" : "模型连接失败。"), result.ok ? "success" : "error");
    } else if (kind === "models") {
      const result = await api("/api/models", payload);
      const models = Array.isArray(result.models) ? result.models : [];
      populateModels(models);
      configMessage(models.length ? `已获取 ${models.length} 个模型。点击模型名称输入框查看，也可以直接输入其他模型 ID。` : "服务未返回模型列表。仍可按照服务商文档手动填写模型 ID。", "success");
    }
  } catch (error) { configMessage(error.message, "error"); }
  finally {
    configBusy = false;
    controls.forEach(button => { button.disabled = false; });
    $("#delete-key").disabled = !state.config?.has_api_key;
  }
}

$$(".nav-button").forEach(button => button.addEventListener("click", () => selectTab(button.dataset.tab)));
$(".brand").addEventListener("click", event => { event.preventDefault(); selectTab("chat"); });
window.addEventListener("hashchange", () => selectTab(window.location.hash.slice(1), false));
$("#model-status").addEventListener("click", () => selectTab("settings"));
$("#refresh-status").addEventListener("click", () => refreshStatus());
$$(".mode-button").forEach(button => button.addEventListener("click", () => setMode(button.dataset.mode)));
$("#chat-form").addEventListener("submit", event => { event.preventDefault(); sendQuestion($("#question").value); });
$("#question").addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); sendQuestion($("#question").value); }
});
$$(".sample-button").forEach(button => button.addEventListener("click", () => sendQuestion(button.dataset.question, button.dataset.demo)));
$("#clear-chat").addEventListener("click", () => {
  state.history = [];
  state.requestId += 1;
  $("#messages").replaceChildren();
  $("#chat-welcome").hidden = false;
  $("#trace-placeholder").hidden = false;
  $("#trace-result").hidden = true;
  $("#question").value = "";
});
$("#try-demo").addEventListener("click", () => { setMode("demo"); selectTab("chat"); });
$("#refresh-ontology").addEventListener("click", async () => { await loadOntology(); await refreshStatus(true); });
$$(".catalog-button").forEach(button => button.addEventListener("click", () => { state.catalogType = button.dataset.catalog; renderCatalog(); }));
$("#catalog-search").addEventListener("input", renderCatalog);
$("#provider").addEventListener("change", async () => {
  configMessage("");
  $("#api-key").value = "";
  await loadConfig($("#provider").value);
});
$("#toggle-key").addEventListener("click", () => {
  const isHidden = $("#api-key").type === "password";
  $("#api-key").type = isHidden ? "text" : "password";
  $("#toggle-key").textContent = isHidden ? "隐藏" : "显示";
  $("#toggle-key").setAttribute("aria-label", isHidden ? "隐藏 API Key" : "显示 API Key");
});
$("#config-form").addEventListener("submit", event => { event.preventDefault(); configAction("save"); });
$("#test-model").addEventListener("click", () => configAction("test"));
$("#refresh-models").addEventListener("click", () => configAction("models"));
$("#delete-key").addEventListener("click", () => configAction("clear"));

selectTab(window.location.hash.slice(1), false);
renderSummary();
Promise.allSettled([refreshStatus(true), loadConfig()]);
setTimeout(() => {
  if (state.status && !state.status.ontology?.ok) refreshStatus(true);
}, 15000);
