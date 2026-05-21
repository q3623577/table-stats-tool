const STEPS = {
  upload: 0,
  template: 1,
  mapping: 2,
  filters: 3,
  calculations: 4,
  validation: 5,
};

const STEP_NAMES = ["upload", "template", "mapping", "filters", "calculations", "validation"];
const DEFAULT_PREVIEW_LIMIT = 5;
const DEFAULT_SUMMARY_LIMIT = 5;
const DEFAULT_DERIVED_LIMIT = 8;

let datasetId = null;
let datasetColumns = [];
let currentRule = createEmptyRule();
let currentValidation = null;
let currentStep = STEPS.upload;
let currentExportOptions = createDefaultExportOptions();
let pendingSpecConfirmFeedback = null;
let extractTemplates = [];
let lastUsedExtractTemplateId = null;
let dragExtractColumnIndex = null;
let extractTemplateFeedback = "";
let editingExtractColumnId = null;
let hasLocalExtractColumnEdits = false;

const fileInput = document.getElementById("fileInput");
const uploadButton = document.getElementById("uploadButton");
const uploadStatus = document.getElementById("uploadStatus");
const previewColumns = document.getElementById("previewColumns");
const previewMeta = document.getElementById("previewMeta");
const previewTable = document.getElementById("previewTable");
const baseUrlInput = document.getElementById("baseUrlInput");
const apiKeyInput = document.getElementById("apiKeyInput");
const modelInput = document.getElementById("modelInput");
const saveSettingsButton = document.getElementById("saveSettingsButton");
const settingsStatus = document.getElementById("settingsStatus");
const templateNameInput = document.getElementById("templateNameInput");
const saveTemplateButton = document.getElementById("saveTemplateButton");
const refreshTemplatesButton = document.getElementById("refreshTemplatesButton");
const blankTemplateButton = document.getElementById("blankTemplateButton");
const templateList = document.getElementById("templateList");
const wizardStatus = document.getElementById("wizardStatus");
const mappingList = document.getElementById("mappingList");
const filterList = document.getElementById("filterList");
const groupByList = document.getElementById("groupByList");
const derivedFieldList = document.getElementById("derivedFieldList");
const aggregationList = document.getElementById("aggregationList");
const addMappingButton = document.getElementById("addMappingButton");
const addFilterButton = document.getElementById("addFilterButton");
const addGroupButton = document.getElementById("addGroupButton");
const addDerivedFieldButton = document.getElementById("addDerivedFieldButton");
const addAggregationButton = document.getElementById("addAggregationButton");
const validateButton = document.getElementById("validateButton");
const executeButton = document.getElementById("executeButton");
const executeStatus = document.getElementById("executeStatus");
const validationSummary = document.getElementById("validationSummary");
const blockingIssues = document.getElementById("blockingIssues");
const warningIssues = document.getElementById("warningIssues");
const validationStats = document.getElementById("validationStats");
const validationPreviewMeta = document.getElementById("validationPreviewMeta");
const validationPreviewTable = document.getElementById("validationPreviewTable");
const validationSummaryMeta = document.getElementById("validationSummaryMeta");
const validationSummaryTable = document.getElementById("validationSummaryTable");
const validationDerivedMeta = document.getElementById("validationDerivedMeta");
const validationDerivedTable = document.getElementById("validationDerivedTable");
const specIssueList = document.getElementById("specIssueList");
const specIssueToolbar = document.getElementById("specIssueToolbar");
const specIssueToolbarSummary = document.getElementById("specIssueToolbarSummary");
const specIssueBulkApplyAiButton = document.getElementById("specIssueBulkApplyAiButton");
const specIssueBulkApplySelectedAiButton = document.getElementById("specIssueBulkApplySelectedAiButton");
const specIssueBulkConfirmCurrentButton = document.getElementById("specIssueBulkConfirmCurrentButton");
const specIssueBulkSaveManualButton = document.getElementById("specIssueBulkSaveManualButton");
const exportModeSelect = document.getElementById("exportModeSelect");
const extractRowScopeSelect = document.getElementById("extractRowScopeSelect");
const extractTemplateSelect = document.getElementById("extractTemplateSelect");
const extractTemplateNameInput = document.getElementById("extractTemplateNameInput");
const extractTemplateRememberInput = document.getElementById("extractTemplateRememberInput");
const applyExtractTemplateButton = document.getElementById("applyExtractTemplateButton");
const saveExtractTemplateButton = document.getElementById("saveExtractTemplateButton");
const renameExtractTemplateButton = document.getElementById("renameExtractTemplateButton");
const deleteExtractTemplateButton = document.getElementById("deleteExtractTemplateButton");
const extractTemplateStatus = document.getElementById("extractTemplateStatus");
const extractFieldChoices = document.getElementById("extractFieldChoices");
const selectedExtractFields = document.getElementById("selectedExtractFields");
const extractPreviewSummary = document.getElementById("extractPreviewSummary");
const extractAutoFields = document.getElementById("extractAutoFields");
const extractExtraFields = document.getElementById("extractExtraFields");
const extractPreviewMeta = document.getElementById("extractPreviewMeta");
const extractPreviewTable = document.getElementById("extractPreviewTable");
const specIssueSectionTitle = document.getElementById("specIssueSectionTitle");
const validationSummarySectionTitle = document.getElementById("validationSummarySectionTitle");
const validationPreviewSectionTitle = document.getElementById("validationPreviewSectionTitle");
const validationDerivedSectionTitle = document.getElementById("validationDerivedSectionTitle");
const extractPreviewSectionTitle = document.getElementById("extractPreviewSectionTitle");
const extractPreviewBody = document.querySelector("#extractPreviewSection .collapsible-body");

loadSettings();
loadTemplates();
loadExtractTemplates();
mountSelectedExtractPane();
repairExtractValidationCopy();
renderPreview([], []);
renderValidationReport();
goToStep(STEPS.upload);

uploadButton.addEventListener("click", async () => {
  const file = fileInput.files[0];
  if (!file) {
    uploadStatus.textContent = "请先选择一个 CSV 或 Excel 文件。";
    return;
  }

  const formData = new FormData();
  formData.append("file", file);
  uploadButton.disabled = true;
  uploadStatus.textContent = "正在上传并解析...";

  try {
    const response = await fetch("/api/files/upload", { method: "POST", body: formData });
    const payload = await response.json();
    if (!response.ok) {
      uploadStatus.textContent = payload.detail || "上传失败";
      return;
    }

    datasetId = payload.dataset_id;
    datasetColumns = payload.columns || [];
    currentRule = createEmptyRule(datasetId);
    currentExportOptions = createDefaultExportOptions();
    currentValidation = null;
    await loadExtractTemplates();
    await autoApplyLastExtractTemplate();
    uploadStatus.textContent = `已上传 ${payload.filename}`;
    showUploadedPreview(payload);
  } catch (error) {
    uploadStatus.textContent = `上传失败：${error.message || "请稍后重试"}`;
  } finally {
    uploadButton.disabled = false;
  }
});

saveSettingsButton?.addEventListener("click", async () => {
  saveSettingsButton.disabled = true;
  settingsStatus.textContent = "正在保存...";

  try {
    const response = await fetch("/api/settings/ai", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: baseUrlInput.value,
        api_key: apiKeyInput.value,
        model: modelInput.value,
      }),
    });
    const payload = await response.json();
    settingsStatus.textContent = response.ok ? `已保存模型：${payload.model || "未设置"}` : payload.detail || "保存失败";
  } catch (error) {
    settingsStatus.textContent = `保存失败：${error.message || "请稍后重试"}`;
  } finally {
    saveSettingsButton.disabled = false;
  }
});

saveTemplateButton.addEventListener("click", async () => {
  syncRuleFromEditor();
  syncExportOptionsFromEditor();
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
  Object.assign(currentRule, currentExportOptions);
  saveTemplateButton.disabled = true;

  try {
    const response = await fetch("/api/templates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: templateNameInput.value || "未命名模板",
        ...currentRule,
      }),
    });
    const payload = await response.json();
    executeStatus.textContent = response.ok ? `模板已保存：${payload.name}` : payload.detail || "模板保存失败";
    if (response.ok) {
      await loadTemplates();
    }
  } catch (error) {
    executeStatus.textContent = `模板保存失败：${error.message || "请稍后重试"}`;
  } finally {
    saveTemplateButton.disabled = false;
  }
});

refreshTemplatesButton.addEventListener("click", loadTemplates);

blankTemplateButton.addEventListener("click", () => {
  currentRule = createEmptyRule(datasetId);
  currentExportOptions = createDefaultExportOptions();
  reconcileExtractColumnConfigs();
  currentValidation = null;
  templateNameInput.value = "";
  renderRuleEditor();
  wizardStatus.textContent = "已切换到空白规则，请从字段映射开始配置。";
  renderValidationReport();
  goToStep(STEPS.mapping);
});

addMappingButton.addEventListener("click", () => {
  syncMappingsFromEditor();
  currentRule.field_mappings.push(createEmptyMapping());
  renderMappings();
});

addFilterButton.addEventListener("click", () => {
  syncFiltersFromEditor();
  currentRule.filters.push({ field: "", operator: "equals", value: "" });
  renderFilters();
});

addGroupButton.addEventListener("click", () => {
  syncGroupByFromEditor();
  currentRule.group_by.push("");
  renderGroupBy();
});

addDerivedFieldButton.addEventListener("click", () => {
  syncCalculationsFromEditor();
  currentRule.derived_fields.push(createEmptyDerivedField());
  renderCalculationsStep();
});

addAggregationButton.addEventListener("click", () => {
  syncCalculationsFromEditor();
  currentRule.aggregations.push({ name: "", field: "", operation: "sum" });
  renderCalculationsStep();
});

validateButton.addEventListener("click", runValidation);

async function runValidation() {
  if (!datasetId) {
    executeStatus.textContent = "请先上传表格。";
    return;
  }
  if (!areMappingsReady()) {
    executeStatus.textContent = "请先完成字段映射，并至少配置一个分组字段和一个聚合指标。";
    return;
  }

  syncRuleFromEditor();
  syncExportOptionsFromEditor();
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
  Object.assign(currentRule, currentExportOptions);
  validateButton.disabled = true;
  executeButton.disabled = true;
  executeStatus.textContent = "正在执行前检查：计算命中样例、汇总预览和派生解释...";

  try {
    const response = await fetch("/api/rules/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentRule),
    });
    const payload = await response.json();
    if (!response.ok) {
      executeStatus.textContent = payload.detail || "执行前检查失败";
      return;
    }

    currentValidation = payload;
    hasLocalExtractColumnEdits = false;
    renderValidationReport();
    executeButton.disabled = payload.blocking_errors.length > 0;
    const baseStatus = payload.blocking_errors.length
      ? "存在阻断错误，请先修复后再导出。"
      : `执行前检查通过，可以导出结果。${payload.cache_hit ? " 已复用最近一次缓存结果。" : ""}`;
    executeStatus.textContent = consumePendingSpecConfirmFeedback(payload, baseStatus);
  } catch (error) {
    executeStatus.textContent = `执行前检查失败：${error.message || "请稍后重试"}`;
  } finally {
    validateButton.disabled = false;
  }
}

executeButton.addEventListener("click", async () => {
  if (!datasetId) {
    executeStatus.textContent = "请先上传表格。";
    return;
  }

  if (!currentValidation) {
    executeStatus.textContent = "请先执行前检查。";
    return;
  }

  if (currentValidation.blocking_errors?.length) {
    executeStatus.textContent = "当前仍有阻断错误，请先修复。";
    return;
  }

  syncRuleFromEditor();
  syncExportOptionsFromEditor();
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
  Object.assign(currentRule, currentExportOptions);
  executeButton.disabled = true;
  executeStatus.textContent = "正在执行并导出...";

  try {
    const response = await fetch("/api/rules/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(currentRule),
    });

    if (!response.ok) {
      const payload = await response.json();
      executeStatus.textContent = payload.detail || "执行失败";
      return;
    }

    const blob = await response.blob();
    const cacheState = response.headers.get("X-Table-Stats-Cache");
    const evaluateMs = response.headers.get("X-Table-Stats-Evaluate-Ms");
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = currentExportOptions.export_mode === "extract_only" ? "字段提取结果.xlsx" : "统计结果.xlsx";
    anchor.click();
    URL.revokeObjectURL(url);

    const stats = currentValidation.stats || {};
    const extractInfo = currentValidation.extract_total_rows ? `，提取 ${currentValidation.extract_total_rows} 行` : "";
    const summaryInfo = currentExportOptions.export_mode === "extract_only" ? "" : `，输出 ${stats.group_count || 0} 个分组`;
    executeStatus.textContent =
      `导出完成。命中 ${stats.matched_rows || 0} 行，过滤 ${stats.filtered_out_rows || 0} 行${extractInfo}${summaryInfo}。${cacheState === "hit" ? " 已复用最近一次检查结果。" : ""}${evaluateMs ? ` 计算耗时 ${evaluateMs} ms。` : ""}`;
  } catch (error) {
    executeStatus.textContent = `执行失败：${error.message || "请稍后重试"}`;
  } finally {
    executeButton.disabled = false;
  }
});

document.querySelectorAll("[data-step-target]").forEach((button) => {
  button.addEventListener("click", () => {
    const stepName = button.dataset.stepTarget;
    goToStep(STEPS[stepName]);
  });
});

document.querySelectorAll("[data-go-step]").forEach((button) => {
  button.addEventListener("click", () => {
    const stepName = button.dataset.goStep;
    goToStep(STEPS[stepName]);
  });
});

exportModeSelect?.addEventListener("change", handleExportOptionsChanged);
extractRowScopeSelect?.addEventListener("change", handleExportOptionsChanged);
specIssueBulkApplyAiButton?.addEventListener("click", async () => {
  await confirmSpecIssuesFromSelection("all_ai");
});
specIssueBulkApplySelectedAiButton?.addEventListener("click", async () => {
  await confirmSpecIssuesFromSelection("selected_ai");
});
specIssueBulkConfirmCurrentButton?.addEventListener("click", async () => {
  await confirmSpecIssuesFromSelection("selected_current");
});
specIssueBulkSaveManualButton?.addEventListener("click", async () => {
  await confirmSpecIssuesFromSelection("selected_manual");
});
extractTemplateSelect?.addEventListener("change", () => {
  const template = extractTemplates.find((item) => item.id === extractTemplateSelect.value);
  if (template) {
    extractTemplateNameInput.value = template.name || "";
    extractTemplateRememberInput.checked = template.remember_last_used !== false;
  }
  renderExtractTemplateControls();
});
applyExtractTemplateButton?.addEventListener("click", async () => {
  const templateId = extractTemplateSelect?.value || currentExportOptions.extract_template_id;
  if (!templateId) {
    extractTemplateFeedback = "请先选择提取模板。";
    renderExtractTemplateControls();
    return;
  }

  applyExtractTemplateButton.disabled = true;
  try {
    const response = await fetch(`/api/extract-templates/${templateId}`);
    const template = await response.json();
    if (!response.ok) {
      extractTemplateFeedback = template.detail || "提取模板读取失败。";
      return;
    }
    await applyExtractTemplateRecord(template, true);
  } catch (error) {
    extractTemplateFeedback = `提取模板读取失败：${error.message || "请稍后重试"}`;
  } finally {
    applyExtractTemplateButton.disabled = false;
    renderExtractTemplateControls();
  }
});
saveExtractTemplateButton?.addEventListener("click", async () => {
  syncExportOptionsFromEditor();
  reconcileExtractColumnConfigs();
  const templateName = (extractTemplateNameInput?.value || "").trim() || "未命名提取模板";
  saveExtractTemplateButton.disabled = true;

  try {
    const response = await fetch("/api/extract-templates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: templateName,
        columns: currentExportOptions.extract_column_configs,
        remember_last_used: extractTemplateRememberInput?.checked !== false,
      }),
    });
    const payload = await response.json();
    if (!response.ok) {
      extractTemplateFeedback = payload.detail || "提取模板保存失败。";
      return;
    }

    currentExportOptions.extract_template_id = payload.id;
    if (extractTemplateNameInput) {
      extractTemplateNameInput.value = payload.name || templateName;
      extractTemplateNameInput.dataset.boundTemplateId = payload.id;
    }
    extractTemplates = [
      ...extractTemplates.filter((template) => template.id !== payload.id),
      payload,
    ].sort((left, right) => left.name.localeCompare(right.name, "zh-CN"));

    let refreshError = null;
    let lastUsedError = null;
    try {
      await loadExtractTemplates({ throwOnError: true });
    } catch (error) {
      refreshError = error;
    }

    if (extractTemplateRememberInput?.checked !== false) {
      try {
        await saveLastUsedExtractTemplate(payload.id);
      } catch (error) {
        lastUsedError = error;
      }
    }

    extractTemplateFeedback = refreshError
      ? `模板已创建，但刷新模板列表失败：${refreshError.message || "请稍后重试"}`
      : lastUsedError
        ? `模板已创建，但记住最近模板失败：${lastUsedError.message || "请稍后重试"}`
        : `已保存提取模板：${payload.name}`;
    renderValidationReport();
  } catch (error) {
    extractTemplateFeedback = `提取模板保存失败：${error.message || "请稍后重试"}`;
  } finally {
    saveExtractTemplateButton.disabled = false;
    renderExtractTemplateControls();
  }
});
renameExtractTemplateButton?.addEventListener("click", async () => {
  const templateId = extractTemplateSelect?.value || currentExportOptions.extract_template_id;
  const templateName = (extractTemplateNameInput?.value || "").trim();
  if (!templateId) {
    extractTemplateFeedback = "请先选择要重命名的提取模板。";
    renderExtractTemplateControls();
    return;
  }
  if (!templateName) {
    extractTemplateFeedback = "请输入提取模板名称。";
    renderExtractTemplateControls();
    return;
  }

  renameExtractTemplateButton.disabled = true;
  try {
    const response = await fetch(`/api/extract-templates/${templateId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: templateName }),
    });
    const payload = await response.json();
    if (!response.ok) {
      extractTemplateFeedback = payload.detail || "提取模板重命名失败。";
      return;
    }

    currentExportOptions.extract_template_id = payload.id;
    extractTemplateFeedback = `已重命名提取模板：${payload.name}`;
    await loadExtractTemplates();
    renderValidationReport();
  } catch (error) {
    extractTemplateFeedback = `提取模板重命名失败：${error.message || "请稍后重试"}`;
  } finally {
    renameExtractTemplateButton.disabled = false;
    renderExtractTemplateControls();
  }
});
deleteExtractTemplateButton?.addEventListener("click", async () => {
  const templateId = extractTemplateSelect?.value || currentExportOptions.extract_template_id;
  if (!templateId) {
    extractTemplateFeedback = "请先选择要删除的提取模板。";
    renderExtractTemplateControls();
    return;
  }

  deleteExtractTemplateButton.disabled = true;
  try {
    const response = await fetch(`/api/extract-templates/${templateId}`, { method: "DELETE" });
    const payload = await response.json();
    if (!response.ok) {
      extractTemplateFeedback = payload.detail || "提取模板删除失败。";
      return;
    }

    currentExportOptions.extract_template_id = null;
    extractTemplateFeedback = "提取模板已删除。";
    await loadExtractTemplates();
    reconcileExtractColumnConfigs();
    renderValidationReport();
  } catch (error) {
    extractTemplateFeedback = `提取模板删除失败：${error.message || "请稍后重试"}`;
  } finally {
    deleteExtractTemplateButton.disabled = false;
    renderExtractTemplateControls();
  }
});

function createEmptyRule(nextDatasetId = null) {
  return {
    dataset_id: nextDatasetId,
    natural_language_request: "",
    field_mappings: [],
    filters: [],
    group_by: [],
    derived_fields: [],
    aggregations: [],
    requires_confirmation: true,
  };
}

function createDefaultExportOptions() {
  return {
    export_mode: "summary_with_extract",
    extract_row_scope: "matched_only",
    extra_extract_fields: [],
    extract_template_id: null,
    extract_column_configs: [],
  };
}

function createEmptyMapping() {
  const defaultSourceColumn = datasetColumns[0] || "";
  return {
    logical_name: defaultSourceColumn,
    source_column: defaultSourceColumn,
    confidence: 1,
    confirmed: true,
    reasoning: "",
  };
}

function createEmptyDerivedField() {
  const defaultField = getFieldReferenceOptions()[0] || "";
  return {
    name: "",
    operation: "multiply",
    operands: [
      { type: "field", field: defaultField, value: null },
      { type: "field", field: defaultField, value: null },
    ],
  };
}

async function loadSettings() {
  if (!baseUrlInput || !apiKeyInput || !modelInput || !settingsStatus) {
    return;
  }

  try {
    const response = await fetch("/api/settings/ai");
    const payload = await response.json();
    baseUrlInput.value = payload.base_url || "";
    apiKeyInput.value = payload.api_key || "";
    modelInput.value = payload.model || "";
  } catch (error) {
    settingsStatus.textContent = `读取 AI 设置失败：${error.message || "请稍后重试"}`;
  }
}

async function loadTemplates() {
  try {
    const response = await fetch("/api/templates");
    if (!response.ok) {
      templateList.innerHTML = '<li class="template-empty">模板读取失败</li>';
      return;
    }

    const templates = await response.json();
    templateList.innerHTML = "";
    if (!templates.length) {
      templateList.innerHTML = '<li class="template-empty">暂无模板</li>';
      return;
    }

    templates.forEach((template, index) => {
      const listItem = document.createElement("li");
      const badge = index === 0 ? '<span class="template-badge">默认模板</span>' : "";
      const templateColumns = (template.field_mappings || [])
        .map((mapping) => mapping.source_column)
        .filter(Boolean);
      const matchedCount = datasetColumns.length
        ? templateColumns.filter((column) => datasetColumns.includes(column)).length
        : templateColumns.length;
      const missingCount = Math.max(templateColumns.length - matchedCount, 0);
      const templateHint = datasetColumns.length
        ? `当前文件匹配 ${matchedCount}/${templateColumns.length || 0} 个字段${missingCount ? `，缺失 ${missingCount} 个` : "，可直接套用"}`
        : `模板包含 ${templateColumns.length || 0} 个字段映射`;
      listItem.innerHTML = `
        <div class="template-meta">
          <strong>${escapeHtml(template.name)}</strong>
          ${badge}
          <span class="muted">${escapeHtml((template.group_by || []).join(" + ") || "未设置分组字段")}</span>
          <span class="muted">${escapeHtml(templateHint)}</span>
        </div>
        <div class="template-actions">
          <button data-action="apply-template" data-template-id="${template.id}" class="ghost">套用</button>
          <button data-action="copy-template" data-template-id="${template.id}" class="ghost">复制</button>
          <button data-action="delete-template" data-template-id="${template.id}" class="ghost">删除</button>
        </div>
      `;

      listItem.querySelector('[data-action="apply-template"]').addEventListener("click", async () => {
        const detailResponse = await fetch(`/api/templates/${template.id}`);
        currentRule = await detailResponse.json();
        currentRule.dataset_id = datasetId;
        currentExportOptions = buildExportOptionsFromRule(currentRule);
        reconcileExtractColumnConfigs();
        currentValidation = null;
        templateNameInput.value = currentRule.name || "";
        renderRuleEditor();
        renderValidationReport();
        wizardStatus.textContent = "模板已套用，请先确认字段映射中的待匹配项。";
        goToStep(STEPS.mapping);
      });

      listItem.querySelector('[data-action="copy-template"]').addEventListener("click", async () => {
        const detailResponse = await fetch(`/api/templates/${template.id}`);
        const payload = await detailResponse.json();
        const copyResponse = await fetch("/api/templates", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...payload, id: undefined, name: `${payload.name} 副本` }),
        });
        if (!copyResponse.ok) {
          executeStatus.textContent = "模板复制失败";
          return;
        }
        executeStatus.textContent = `模板已复制：${payload.name} 副本`;
        await loadTemplates();
      });

      listItem.querySelector('[data-action="delete-template"]').addEventListener("click", async () => {
        const deleteResponse = await fetch(`/api/templates/${template.id}`, { method: "DELETE" });
        if (!deleteResponse.ok) {
          executeStatus.textContent = "模板删除失败";
          return;
        }
        executeStatus.textContent = `模板已删除：${template.name}`;
        await loadTemplates();
      });

      templateList.appendChild(listItem);
    });
  } catch (error) {
    templateList.innerHTML = '<li class="template-empty">模板读取失败</li>';
    executeStatus.textContent = `模板读取失败：${error.message || "请稍后重试"}`;
  }
}

function buildExportOptionsFromRule(rule) {
  return {
    export_mode: rule?.export_mode || "summary_with_extract",
    extract_row_scope: rule?.extract_row_scope || "matched_only",
    extra_extract_fields: [...(rule?.extra_extract_fields || [])],
    extract_template_id: rule?.extract_template_id || null,
    extract_column_configs: (rule?.extract_column_configs || []).map((column, index) => ({
      field_key: column.field_key,
      field_kind: column.field_kind,
      display_name: column.display_name || column.field_key,
      enabled: column.enabled !== false,
      order: Number.isFinite(column.order) ? Number(column.order) : index,
      source_status: column.source_status || "available",
    })),
  };
}

async function loadExtractTemplates(options = {}) {
  const { throwOnError = false } = options;
  const previousTemplates = [...extractTemplates];
  const previousLastUsedTemplateId = lastUsedExtractTemplateId;
  try {
    const [listResponse, lastUsedResponse] = await Promise.all([
      fetch("/api/extract-templates"),
      fetch("/api/extract-templates/last-used"),
    ]);
    if (!listResponse.ok) {
      throw new Error(await extractResponseError(listResponse, "提取模板列表读取失败"));
    }
    const templateList = await listResponse.json();

    if (!lastUsedResponse.ok) {
      throw new Error(await extractResponseError(lastUsedResponse, "最近使用提取模板读取失败"));
    }
    const lastUsedPayload = await lastUsedResponse.json();

    extractTemplates = templateList;
    lastUsedExtractTemplateId = lastUsedPayload.template_id || null;
  } catch (error) {
    extractTemplates = previousTemplates;
    lastUsedExtractTemplateId = previousLastUsedTemplateId;
    if (extractTemplateStatus) {
      extractTemplateStatus.textContent = `提取模板读取失败：${error.message || "请稍后重试"}`;
    }
    if (throwOnError) {
      throw error;
    }
  }
  renderExtractTemplateControls();
}

async function autoApplyLastExtractTemplate() {
  if (!lastUsedExtractTemplateId) {
    reconcileExtractColumnConfigs();
    renderValidationReport();
    return;
  }
  const template = extractTemplates.find((item) => item.id === lastUsedExtractTemplateId && item.remember_last_used !== false);
  if (!template) {
    reconcileExtractColumnConfigs();
    return;
  }
  await applyExtractTemplateRecord(template, false);
}

async function saveLastUsedExtractTemplate(templateId) {
  const previousTemplateId = lastUsedExtractTemplateId;
  lastUsedExtractTemplateId = templateId || null;
  const response = await fetch("/api/extract-templates/last-used", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ template_id: lastUsedExtractTemplateId }),
  });
  if (!response.ok) {
    lastUsedExtractTemplateId = previousTemplateId;
    throw new Error(await extractResponseError(response, "最近使用提取模板保存失败"));
  }
  return response.json();
}

function goToStep(stepIndex) {
  if (stepIndex !== currentStep) {
    syncCurrentStepFromEditor();
  }
  if (!canEnterStep(stepIndex)) {
    wizardStatus.textContent = getStepBlockMessage(stepIndex);
    return;
  }

  currentStep = stepIndex;
  document.querySelectorAll(".wizard-step").forEach((stepSection) => {
    const sectionStep = STEPS[stepSection.dataset.step];
    stepSection.classList.toggle("is-active", sectionStep === currentStep);
  });

  document.querySelectorAll("[data-step-target]").forEach((button) => {
    const buttonStep = STEPS[button.dataset.stepTarget];
    button.classList.toggle("is-active", buttonStep === currentStep);
    button.classList.toggle("is-complete", buttonStep < currentStep);
  });

  renderCurrentStep();
}

function canEnterStep(stepIndex) {
  if (stepIndex <= STEPS.upload) {
    return true;
  }
  if (!datasetId) {
    return false;
  }
  if (stepIndex <= STEPS.template) {
    return true;
  }
  if (stepIndex <= STEPS.mapping) {
    return true;
  }

  if (stepIndex <= STEPS.calculations) {
    return areMappingsReady();
  }

  return areMappingsReady();
}

function getStepBlockMessage(stepIndex) {
  if (stepIndex > STEPS.upload && !datasetId) {
    return "请先上传表格，再进入后续步骤。";
  }
  if (stepIndex >= STEPS.filters && !areMappingsReady()) {
    return "请先完成字段映射，至少确保显示字段名、源字段和确认状态都已设置。";
  }
  if (stepIndex >= STEPS.validation) {
    return "执行前检查需要至少一个分组字段和一个聚合指标。";
  }
  return "请先完成当前步骤。";
}

function areMappingsReady() {
  return currentRule.field_mappings.length > 0 && currentRule.field_mappings.every((mapping) => (
    mapping.logical_name && mapping.source_column && mapping.confirmed && datasetColumns.includes(mapping.source_column)
  ));
}

function renderPreview(columns, rows) {
  previewColumns.innerHTML = columns.map((column) => `<span class="pill">${escapeHtml(column)}</span>`).join("");
  previewMeta.textContent = rows.length ? `当前展示前 ${rows.length} 行预览。` : "";
  if (!rows.length) {
    previewTable.innerHTML = "";
    return;
  }
  previewTable.innerHTML = buildTableMarkup(columns, rows);
}

function showUploadedPreview(payload) {
  wizardStatus.textContent = "文件已上传，请先检查预览；确认无误后再进入下一步选择模板。";
  const shownRows = (payload.preview_rows || []).length;
  const totalRows = payload.total_rows || shownRows;
  const parseMs = payload.timings_ms?.parse ?? 0;
  uploadStatus.textContent = `已上传 ${payload.filename}，显示 ${shownRows}/${totalRows} 行，解析耗时 ${parseMs} ms。`;
  renderPreview(payload.columns || [], payload.preview_rows || []);
  renderValidationReport();
  goToStep(STEPS.upload);
}

function renderCurrentStep() {
  if (currentStep === STEPS.mapping) {
    renderMappings();
    return;
  }
  if (currentStep === STEPS.filters) {
    renderFilterStep();
    return;
  }
  if (currentStep === STEPS.calculations) {
    renderCalculationsStep();
    return;
  }
  if (currentStep === STEPS.validation) {
    renderValidationReport();
  }
}

function renderRuleEditor() {
  renderMappings();
  renderFilterStep();
  renderCalculationsStep();
}

function renderFilterStep() {
  renderFilters();
  renderGroupBy();
}

function renderCalculationsStep() {
  renderDerivedFields();
  renderAggregations();
}

function renderValidationReport() {
  const report = currentValidation || {
    blocking_errors: [],
    warnings: [],
    spec_parse_issues: [],
    preview_rows: [],
    derived_field_samples: [],
    summary_preview: [],
    extract_preview_rows: [],
    extract_field_names: [],
    extract_total_rows: 0,
    stats: {},
    cache_hit: false,
    preview_total_count: 0,
    summary_total_count: 0,
    derived_sample_total_count: 0,
    timings_ms: {},
  };

  if (report.extract_columns?.length && !hasLocalExtractColumnEdits) {
    currentExportOptions.extract_column_configs = report.extract_columns.map((column, index) => normalizeExtractColumnConfig(column, index));
  }

  renderIssueList(blockingIssues, report.blocking_errors, "目前没有阻断错误。", "is-danger");
  renderIssueList(warningIssues, report.warnings, "目前没有警告。", "is-warning");
  renderSpecParseIssues(report.spec_parse_issues || []);
  renderValidationControls();
  renderStats(report.stats || {});
  renderTable(validationPreviewTable, report.preview_rows || []);
  renderTable(validationSummaryTable, report.summary_preview || []);
  renderTable(validationDerivedTable, report.derived_field_samples || []);
  renderTable(extractPreviewTable, report.extract_preview_rows || []);
  validationPreviewMeta.textContent = buildPreviewMetaText(report.preview_rows?.length || 0, report.preview_total_count || 0, "命中样例");
  validationSummaryMeta.textContent = buildPreviewMetaText(report.summary_preview?.length || 0, report.summary_total_count || 0, "结果预览");
  validationDerivedMeta.textContent = buildPreviewMetaText(
    report.derived_field_samples?.length || 0,
    report.derived_sample_total_count || 0,
    "派生解释"
  );
  extractPreviewMeta.textContent = buildPreviewMetaText(
    report.extract_preview_rows?.length || 0,
    report.extract_total_rows || 0,
    "提取预览"
  );

  const extractColumns = (report.extract_columns?.length ? report.extract_columns : currentExportOptions.extract_column_configs || [])
    .map((column, index) => normalizeExtractColumnConfig(column, index));
  const enabledColumns = extractColumns.filter((column) => column.enabled && column.source_status != "missing");
  const enabledLabels = enabledColumns.map((column) => column.display_name || column.field_key);
  const statusLabels = extractColumns
    .filter((column) => column.source_status !== "available")
    .map((column) => `${column.display_name || column.field_key} (${getExtractColumnStatusLabel(column.source_status)})`);
  const activeExtractTemplateName = report.extract_template_name
    || extractTemplates.find((template) => template.id === currentExportOptions.extract_template_id)?.name
    || "";

  renderPills(extractAutoFields, enabledLabels.slice(0, 12), "当前还没有启用字段");
  renderPills(extractExtraFields, statusLabels, "当前没有缺失或未入模板字段");
  extractPreviewSummary.textContent = [
    `提取模板：${activeExtractTemplateName || "未套用提取模板"}`,
    `已选字段：${enabledColumns.length} 个`,
    `提取范围：${getRowScopeLabel(currentExportOptions.extract_row_scope)}`,
    `导出模式：${getExportModeLabel(currentExportOptions.export_mode)}`,
    statusLabels.length ? `需关注字段：${statusLabels.length} 个` : "",
    report.extract_total_rows ? `预计导出 ${report.extract_total_rows} 行` : "",
  ].filter(Boolean).join("，");
  validationSummary.textContent = report.stats && Object.keys(report.stats).length
    ? `最近一次检查：命中 ${report.stats.matched_rows || 0} 行，分组 ${report.stats.group_count || 0} 个，提取失败 ${report.stats.extract_number_failures || 0} 次。${report.cache_hit ? " 已复用缓存结果。" : ""}${report.timings_ms?.evaluate ? ` 计算耗时 ${report.timings_ms.evaluate} ms。` : ""}`
    : "";
  setSectionTitle(specIssueSectionTitle, "规格解析问题", report.spec_parse_issues?.length ? `${report.spec_parse_issues.length}` : "");
  setSectionTitle(validationSummarySectionTitle, "结果预览", buildSectionCount(report.summary_preview?.length || 0, report.summary_total_count || 0));
  setSectionTitle(validationPreviewSectionTitle, "命中样例", buildSectionCount(report.preview_rows?.length || 0, report.preview_total_count || 0));
  setSectionTitle(validationDerivedSectionTitle, "派生字段解释", buildSectionCount(report.derived_field_samples?.length || 0, report.derived_sample_total_count || 0));
  setSectionTitle(extractPreviewSectionTitle, "提取设置概览", buildSectionCount(report.extract_preview_rows?.length || 0, report.extract_total_rows || 0));
}

function renderIssueList(container, issues, emptyText, className) {
  container.className = `issue-list ${className}`;
  if (!issues.length) {
    container.innerHTML = `<li class="muted">${escapeHtml(emptyText)}</li>`;
    return;
  }
  container.innerHTML = issues.map((issue) => `<li>${escapeHtml(issue)}</li>`).join("");
}

function renderSpecParseIssues(issues) {
  if (!specIssueList) {
    return;
  }

  if (!issues.length) {
    if (specIssueToolbar) {
      specIssueToolbar.hidden = true;
    }
    specIssueList.innerHTML = `<div class="editor-card compact muted">当前没有需要确认的规格解析问题。</div>`;
    return;
  }

  if (specIssueToolbar) {
    specIssueToolbar.hidden = false;
  }

  specIssueList.innerHTML = issues.map((issue, index) => {
    const resolvedValue = isUsableNumericValue(issue.resolved_value) ? formatDisplayValue(issue.resolved_value) : "未确定";
    const aiSuggestion = hasUsableAiSuggestion(issue)
      ? `
        <div class="issue-meta">
          <strong>AI 建议</strong>
          <span>${escapeHtml(formatDisplayValue(issue.ai_suggestion.resolved_value))} (${escapeHtml(issue.ai_suggestion.confidence || "unknown")})</span>
          ${issue.ai_suggestion.reasoning ? `<span>${escapeHtml(issue.ai_suggestion.reasoning)}</span>` : ""}
        </div>
      `
      : `<div class="issue-meta"><strong>AI 建议</strong><span class="muted">当前没有可用建议，请手动确认。</span></div>`;
    const confirmCurrentDisabled = isUsableNumericValue(issue.resolved_value) ? "" : "disabled";
    const confirmAiDisabled = hasUsableAiSuggestion(issue) ? "" : "disabled";
    const manualValue = isUsableNumericValue(issue.resolved_value) ? formatDisplayValue(issue.resolved_value) : "";
    return `
      <div class="editor-card spec-issue-card" data-spec-issue-index="${index}">
        <div class="spec-issue-header">
          <label class="spec-issue-select">
            <input type="checkbox" data-kind="spec-issue-select" data-index="${index}">
            <span>选中此项</span>
          </label>
          <span class="pill">命中 ${escapeHtml(issue.occurrence_count || 0)} 行</span>
        </div>
        <div class="issue-meta">
          <strong>原始规格</strong>
          <span>${escapeHtml(issue.raw_text || "")}</span>
        </div>
        <div class="issue-meta">
          <strong>规范化</strong>
          <span>${escapeHtml(issue.normalized_text || "")}</span>
        </div>
        <div class="issue-meta">
          <strong>当前解析</strong>
          <span>${escapeHtml(resolvedValue)} (${escapeHtml(issue.confidence || "none")} / ${escapeHtml(issue.method || "unknown")})</span>
        </div>
        <div class="issue-meta">
          <strong>影响范围</strong>
          <span>${escapeHtml(formatSpecIssueSampleRows(issue.sample_rows || []))}</span>
        </div>
        ${aiSuggestion}
        <div class="issue-meta">
          <strong>AI 状态</strong>
          <span class="${issue.ai_status === "suggested" ? "" : "muted"}">${escapeHtml(getAiStatusText(issue))}</span>
          ${issue.ai_message ? `<span class="muted">${escapeHtml(issue.ai_message)}</span>` : ""}
        </div>
        <label>
          手动确认值
          <input
            class="manual-value-input"
            type="number"
            step="any"
            data-kind="spec-issue-manual-value"
            data-index="${index}"
            value="${escapeAttr(manualValue)}"
            placeholder="输入确认后的数量"
          >
        </label>
        <div class="issue-actions">
          <button
            type="button"
            data-action="confirm-current-spec-issue"
            data-index="${index}"
            ${confirmCurrentDisabled}
          >确认当前值</button>
          <button
            type="button"
            class="ghost"
            data-action="confirm-ai-spec-issue"
            data-index="${index}"
            ${confirmAiDisabled}
          >采用 AI 建议</button>
          <button
            type="button"
            class="ghost"
            data-action="save-manual-spec-issue"
            data-index="${index}"
          >保存手动值</button>
        </div>
      </div>
    `;
  }).join("");

  specIssueList.querySelectorAll("[data-action='confirm-current-spec-issue']").forEach((button) => {
    button.addEventListener("click", async () => {
      const index = Number(button.dataset.index);
      await confirmSingleSpecIssue(issues[index], issues[index]?.resolved_value, "deterministic");
    });
  });
  specIssueList.querySelectorAll("[data-action='confirm-ai-spec-issue']").forEach((button) => {
    button.addEventListener("click", async () => {
      const index = Number(button.dataset.index);
      await confirmSingleSpecIssue(issues[index], issues[index]?.ai_suggestion?.resolved_value, "ai");
    });
  });
  specIssueList.querySelectorAll("[data-action='save-manual-spec-issue']").forEach((button) => {
    button.addEventListener("click", async () => {
      const index = Number(button.dataset.index);
      await confirmSingleSpecIssue(issues[index], getSpecIssueManualValue(index), "manual");
    });
  });
  specIssueList.querySelectorAll("[data-kind='spec-issue-select'], [data-kind='spec-issue-manual-value']").forEach((element) => {
    element.addEventListener("change", () => updateSpecIssueToolbar(issues));
    element.addEventListener("input", () => updateSpecIssueToolbar(issues));
  });

  updateSpecIssueToolbar(issues);
}

function setSectionTitle(element, label, countText = "") {
  if (!element) {
    return;
  }
  element.textContent = countText ? `${label} (${countText})` : label;
}

function buildSectionCount(shownCount, totalCount) {
  if (!shownCount && !totalCount) {
    return "";
  }
  if (!totalCount) {
    return String(shownCount);
  }
  return `${shownCount}/${totalCount}`;
}

function getAiStatusText(issue) {
  const status = issue.ai_status || "not_attempted";
  if (status === "suggested") {
    return "已返回 AI 建议";
  }
  if (status === "no_suggestion") {
    return "AI 未给出可用建议";
  }
  if (status === "skipped_unconfigured") {
    return "AI 未配置";
  }
  if (status === "timed_out") {
    return "AI 调用超时";
  }
  if (status === "failed") {
    return "AI 调用失败";
  }
  return "未触发 AI";
}

function isUsableNumericValue(value) {
  return Number.isFinite(Number(value));
}

function hasUsableAiSuggestion(issue) {
  return Boolean(issue?.ai_suggestion && isUsableNumericValue(issue.ai_suggestion.resolved_value));
}

function getSelectedSpecIssueItems(issues) {
  return Array.from(specIssueList.querySelectorAll("[data-kind='spec-issue-select']:checked"))
    .map((input) => {
      const index = Number(input.dataset.index);
      return { index, issue: issues[index] };
    })
    .filter(({ issue }) => Boolean(issue));
}

function getSpecIssueManualValue(index) {
  return document.querySelector(`[data-kind='spec-issue-manual-value'][data-index='${index}']`)?.value ?? "";
}

function buildSpecIssueKey(issueOrEntry) {
  return `${issueOrEntry.target_unit}::${issueOrEntry.normalized_text}`;
}

function buildSpecMemoryEntry(issue, resolvedValue, source) {
  const numericValue = Number(resolvedValue);
  if (!Number.isFinite(numericValue)) {
    return null;
  }
  return {
    raw_text: issue.raw_text,
    normalized_text: issue.normalized_text,
    target_unit: issue.target_unit,
    resolved_value: numericValue,
    source,
  };
}

function updateSpecIssueToolbar(issues) {
  if (!specIssueToolbar || !specIssueToolbarSummary) {
    return;
  }
  const selectedItems = getSelectedSpecIssueItems(issues);
  const allAiCount = issues.filter((issue) => hasUsableAiSuggestion(issue)).length;
  const selectedAiCount = selectedItems.filter(({ issue }) => hasUsableAiSuggestion(issue)).length;
  const selectedCurrentCount = selectedItems.filter(({ issue }) => isUsableNumericValue(issue.resolved_value)).length;
  const selectedManualCount = selectedItems.filter(({ index }) => isUsableNumericValue(getSpecIssueManualValue(index))).length;

  specIssueToolbarSummary.textContent = `${issues.length} 条待确认项，已选择 ${selectedItems.length} 条，可一键应用 ${allAiCount} 条 AI 建议。`;
  specIssueBulkApplyAiButton.disabled = allAiCount === 0;
  specIssueBulkApplySelectedAiButton.disabled = selectedAiCount === 0;
  specIssueBulkConfirmCurrentButton.disabled = selectedCurrentCount === 0;
  specIssueBulkSaveManualButton.disabled = selectedManualCount === 0;
}

function formatSpecIssueSampleRows(sampleRows) {
  if (!sampleRows.length) {
    return "暂无示例行";
  }
  return sampleRows.slice(0, 3).map((row) => {
    const parts = Object.entries(row)
      .filter(([key]) => key !== "__matched__")
      .slice(0, 4)
      .map(([key, value]) => `${key}=${formatDisplayValue(value)}`);
    return parts.join("，");
  }).join(" | ");
}

async function confirmSpecIssuesFromSelection(mode) {
  const issues = currentValidation?.spec_parse_issues || [];
  if (!issues.length) {
    executeStatus.textContent = "当前没有可确认的规格问题。";
    return;
  }

  let entries = [];
  let actionLabel = "规格记忆已保存";
  if (mode === "all_ai") {
    entries = issues
      .filter((issue) => hasUsableAiSuggestion(issue))
      .map((issue) => buildSpecMemoryEntry(issue, issue.ai_suggestion.resolved_value, "ai"))
      .filter(Boolean);
    actionLabel = "已应用全部可用 AI 建议";
  } else if (mode === "selected_ai") {
    entries = getSelectedSpecIssueItems(issues)
      .filter(({ issue }) => hasUsableAiSuggestion(issue))
      .map(({ issue }) => buildSpecMemoryEntry(issue, issue.ai_suggestion.resolved_value, "ai"))
      .filter(Boolean);
    actionLabel = "已对所选项应用 AI 建议";
  } else if (mode === "selected_current") {
    entries = getSelectedSpecIssueItems(issues)
      .filter(({ issue }) => isUsableNumericValue(issue.resolved_value))
      .map(({ issue }) => buildSpecMemoryEntry(issue, issue.resolved_value, "deterministic"))
      .filter(Boolean);
    actionLabel = "已对所选项确认当前值";
  } else if (mode === "selected_manual") {
    entries = getSelectedSpecIssueItems(issues)
      .map(({ index, issue }) => buildSpecMemoryEntry(issue, getSpecIssueManualValue(index), "manual"))
      .filter(Boolean);
    actionLabel = "已保存所选手动值";
  }

  if (!entries.length) {
    executeStatus.textContent = "当前选择中没有可提交的规格确认项。";
    return;
  }

  await submitSpecMemoryEntries(entries, actionLabel);
}

async function confirmSingleSpecIssue(issue, resolvedValue, source) {
  const entry = buildSpecMemoryEntry(issue, resolvedValue, source);
  if (!entry) {
    executeStatus.textContent = "规格确认失败：缺少可写入的数值。";
    return;
  }
  const actionLabel = source === "manual"
    ? "已保存手动确认值"
    : source === "ai"
      ? "已采用 AI 建议"
      : "已确认当前值";
  await submitSpecMemoryEntries([entry], actionLabel);
}

async function submitSpecMemoryEntries(entries, actionLabel) {
  const dedupedEntries = [...new Map(entries.map((entry) => [buildSpecIssueKey(entry), entry])).values()];
  executeStatus.textContent = `正在保存 ${dedupedEntries.length} 条规格记忆...`;
  try {
    const response = await fetch("/api/spec-memory/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entries: dedupedEntries }),
    });
    const payload = await response.json();
    if (!response.ok) {
      executeStatus.textContent = payload.detail || "规格确认失败";
      return;
    }

    const confirmedKeys = dedupedEntries.map((entry) => buildSpecIssueKey(entry));
    pendingSpecConfirmFeedback = {
      keys: confirmedKeys,
      count: dedupedEntries.length,
    };
    pruneCurrentValidationIssues(confirmedKeys);
    executeStatus.textContent = `${actionLabel}，已保存到规格记忆，正在重新检查...`;
    await runValidation();
  } catch (error) {
    executeStatus.textContent = `规格确认失败：${error.message || "请稍后重试"}`;
  }
}

function pruneCurrentValidationIssues(confirmedKeys) {
  if (!currentValidation?.spec_parse_issues?.length) {
    return;
  }
  const confirmedKeySet = new Set(confirmedKeys);
  currentValidation = {
    ...currentValidation,
    spec_parse_issues: currentValidation.spec_parse_issues.filter(
      (issue) => !confirmedKeySet.has(buildSpecIssueKey(issue))
    ),
  };
  renderValidationReport();
}

function consumePendingSpecConfirmFeedback(report, baseMessage) {
  if (!pendingSpecConfirmFeedback) {
    return baseMessage;
  }
  const keySet = new Set(pendingSpecConfirmFeedback.keys);
  const remainingCount = (report.spec_parse_issues || []).filter((issue) => keySet.has(buildSpecIssueKey(issue))).length;
  const confirmedCount = pendingSpecConfirmFeedback.count;
  pendingSpecConfirmFeedback = null;

  if (remainingCount > 0) {
    return `${baseMessage} 已写入 ${confirmedCount} 条规格记忆，但其中 ${remainingCount} 条在重新校验后仍存在，可能未命中已保存记忆。`;
  }
  return `${baseMessage} 已将 ${confirmedCount} 条规格保存到记忆，后续同文本会自动复用。`;
}

function renderStats(stats) {
  const items = [
    ["总行数", stats.total_rows ?? 0],
    ["命中行数", stats.matched_rows ?? 0],
    ["过滤行数", stats.filtered_out_rows ?? 0],
    ["分组数量", stats.group_count ?? 0],
    ["提取尝试次数", stats.extract_number_attempts ?? 0],
    ["提取失败次数", stats.extract_number_failures ?? 0],
  ];
  validationStats.innerHTML = items.map(([label, value]) => `
    <div class="stat-card">
      <div class="stat-label">${escapeHtml(label)}</div>
      <div class="stat-value">${escapeHtml(value)}</div>
    </div>
  `).join("");
}

function renderTable(tableElement, rows) {
  if (!rows.length) {
    tableElement.innerHTML = "";
    return;
  }
  const columns = Object.keys(rows[0]);
  tableElement.innerHTML = buildTableMarkup(columns, rows);
}

function buildTableMarkup(columns, rows) {
  const header = `<tr>${columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}</tr>`;
  const body = rows
    .map((row) => `<tr>${columns.map((column) => `<td>${escapeHtml(formatDisplayValue(row[column]))}</td>`).join("")}</tr>`)
    .join("");
  return `<thead>${header}</thead><tbody>${body}</tbody>`;
}

function formatDisplayValue(value) {
  if (value === null || value === undefined) {
    return "";
  }
  if (typeof value === "number" && Number.isFinite(value)) {
    if (Number.isInteger(value)) {
      return String(value);
    }
    const text = String(value);
    return text
      .replace(/(\.\d*?[1-9])0+$/, "$1")
      .replace(/\.0+$/, "");
  }
  return String(value);
}

function buildPreviewMetaText(shownCount, totalCount, label) {
  if (!shownCount && !totalCount) {
    return "";
  }
  return `${label}当前展示 ${shownCount}/${totalCount} 条。`;
}

function renderMappings() {
  mappingList.innerHTML = "";
  currentRule.field_mappings.forEach((mapping, index) => {
    const row = document.createElement("div");
    row.className = `editor-card ${(mapping.source_column && mapping.logical_name && mapping.confirmed && datasetColumns.includes(mapping.source_column)) ? "" : "pending"}`.trim();
    row.innerHTML = `
      <div class="editor-grid">
        <label>显示字段名<input data-kind="mapping-name" data-index="${index}" value="${escapeAttr(mapping.logical_name || "")}"></label>
        <label>数据源列${buildSelect("mapping-source", index, datasetColumns, mapping.source_column || "")}</label>
        <label>置信度<input data-kind="mapping-confidence" data-index="${index}" type="number" min="0" max="1" step="0.01" value="${mapping.confidence ?? 1}"></label>
        <label class="toggle">已确认<input data-kind="mapping-confirmed" data-index="${index}" type="checkbox" ${mapping.confirmed ? "checked" : ""}></label>
      </div>
      <label>说明<input data-kind="mapping-reasoning" data-index="${index}" value="${escapeAttr(mapping.reasoning || "")}"></label>
      <div class="row-actions"><button data-action="remove-mapping" data-index="${index}" class="ghost">删除字段映射</button></div>
    `;
    mappingList.appendChild(row);

    const sourceSelect = row.querySelector(`[data-kind='mapping-source'][data-index='${index}']`);
    const logicalNameInput = row.querySelector(`[data-kind='mapping-name'][data-index='${index}']`);
    const previousSource = mapping.source_column || "";
    sourceSelect?.addEventListener("change", () => {
      if (!logicalNameInput) {
        return;
      }
      if (!logicalNameInput.value || logicalNameInput.value === previousSource) {
        logicalNameInput.value = sourceSelect.value;
      }
    });
  });

  mappingList.querySelectorAll("[data-action='remove-mapping']").forEach((button) => {
    button.addEventListener("click", () => {
      syncMappingsFromEditor();
      currentRule.field_mappings.splice(Number(button.dataset.index), 1);
      renderMappings();
    });
  });
}

function renderFilters() {
  const fieldOptions = getFieldReferenceOptions();
  filterList.innerHTML = "";
  currentRule.filters.forEach((filter, index) => {
    const row = document.createElement("div");
    row.className = "editor-card";
    row.innerHTML = `
      <div class="editor-grid">
        <label>字段${buildSelect("filter-field", index, fieldOptions, filter.field || "")}</label>
        <label>操作${buildSelect("filter-operator", index, ["equals", "contains", "not_empty"], filter.operator || "equals")}</label>
        <label>值<input data-kind="filter-value" data-index="${index}" value="${escapeAttr(filter.value ?? "")}"></label>
      </div>
      <div class="row-actions"><button data-action="remove-filter" data-index="${index}" class="ghost">删除筛选条件</button></div>
    `;
    filterList.appendChild(row);
  });

  filterList.querySelectorAll("[data-action='remove-filter']").forEach((button) => {
    button.addEventListener("click", () => {
      syncFiltersFromEditor();
      currentRule.filters.splice(Number(button.dataset.index), 1);
      renderFilters();
    });
  });
}

function renderGroupBy() {
  const fieldOptions = getFieldReferenceOptions();
  groupByList.innerHTML = "";
  currentRule.group_by.forEach((fieldName, index) => {
    const row = document.createElement("div");
    row.className = "editor-card compact";
    row.innerHTML = `
      <div class="editor-inline">
        <label>分组字段${buildSelect("group-field", index, fieldOptions, fieldName || "")}</label>
        <button data-action="remove-group" data-index="${index}" class="ghost">删除</button>
      </div>
    `;
    groupByList.appendChild(row);
  });

  groupByList.querySelectorAll("[data-action='remove-group']").forEach((button) => {
    button.addEventListener("click", () => {
      syncGroupByFromEditor();
      currentRule.group_by.splice(Number(button.dataset.index), 1);
      renderGroupBy();
    });
  });
}

function renderDerivedFields() {
  const fieldOptions = getFieldReferenceOptions();
  derivedFieldList.innerHTML = "";
  currentRule.derived_fields.forEach((field, index) => {
    const operandsHtml = field.operands
      .map((operand, operandIndex) => {
        const valueField = operand.type === "literal"
          ? `<label>值<input data-kind="derived-operand-value" data-index="${index}" data-operand-index="${operandIndex}" value="${escapeAttr(operand.value ?? "")}"></label>`
          : `<label>字段${buildSelect("derived-operand-field", `${index}-${operandIndex}`, fieldOptions, operand.field || "", {
              "data-parent-index": index,
              "data-operand-index": operandIndex,
            })}</label>`;

        return `
          <div class="operand-row">
            <label>类型${buildSelect("derived-operand-type", `${index}-${operandIndex}`, ["field", "extract_number", "literal"], operand.type || "field", {
              "data-parent-index": index,
              "data-operand-index": operandIndex,
            })}</label>
            ${valueField}
            <button data-action="remove-operand" data-index="${index}" data-operand-index="${operandIndex}" class="ghost">删除操作数</button>
          </div>
        `;
      })
      .join("");

    const row = document.createElement("div");
    row.className = "editor-card";
    row.innerHTML = `
      <div class="editor-grid">
        <label>输出字段名<input data-kind="derived-name" data-index="${index}" value="${escapeAttr(field.name || "")}"></label>
        <label>运算${buildSelect("derived-operation", index, ["multiply", "add", "subtract", "divide"], field.operation || "multiply")}</label>
      </div>
      <div class="operand-stack">${operandsHtml}</div>
      <div class="row-actions">
        <button data-action="add-operand" data-index="${index}" class="ghost">新增操作数</button>
        <button data-action="remove-derived" data-index="${index}" class="ghost">删除派生字段</button>
      </div>
    `;
    derivedFieldList.appendChild(row);
  });

  derivedFieldList.querySelectorAll("[data-action='add-operand']").forEach((button) => {
    button.addEventListener("click", () => {
      syncCalculationsFromEditor();
      currentRule.derived_fields[Number(button.dataset.index)].operands.push({
        type: "field",
        field: getFieldReferenceOptions()[0] || "",
        value: null,
      });
      renderCalculationsStep();
    });
  });

  derivedFieldList.querySelectorAll("[data-action='remove-operand']").forEach((button) => {
    button.addEventListener("click", () => {
      syncCalculationsFromEditor();
      const parentIndex = Number(button.dataset.index);
      const operandIndex = Number(button.dataset.operandIndex);
      currentRule.derived_fields[parentIndex].operands.splice(operandIndex, 1);
      renderCalculationsStep();
    });
  });

  derivedFieldList.querySelectorAll("[data-action='remove-derived']").forEach((button) => {
    button.addEventListener("click", () => {
      syncCalculationsFromEditor();
      currentRule.derived_fields.splice(Number(button.dataset.index), 1);
      renderCalculationsStep();
    });
  });
}

function renderAggregations() {
  const fieldOptions = getAggregationFieldOptions();
  aggregationList.innerHTML = "";
  currentRule.aggregations.forEach((metric, index) => {
    const row = document.createElement("div");
    row.className = "editor-card";
    row.innerHTML = `
      <div class="editor-grid">
        <label>输出列名<input data-kind="aggregation-name" data-index="${index}" value="${escapeAttr(metric.name || "")}"></label>
        <label>聚合字段${buildSelect("aggregation-field", index, fieldOptions, metric.field || "")}</label>
        <label>聚合方式${buildSelect("aggregation-operation", index, ["sum", "count", "count_distinct"], metric.operation || "sum")}</label>
      </div>
      <div class="row-actions"><button data-action="remove-aggregation" data-index="${index}" class="ghost">删除聚合指标</button></div>
    `;
    aggregationList.appendChild(row);
  });

  aggregationList.querySelectorAll("[data-action='remove-aggregation']").forEach((button) => {
    button.addEventListener("click", () => {
      syncAggregationsFromEditor();
      currentRule.aggregations.splice(Number(button.dataset.index), 1);
      renderAggregations();
    });
  });
}

function syncRuleFromEditor() {
  syncMappingsFromEditor();
  syncFiltersFromEditor();
  syncGroupByFromEditor();
  syncCalculationsFromEditor();
  updateRequiresConfirmation();
}

function buildExecutionPayload() {
  syncRuleFromEditor();
  syncExportOptionsFromEditor();
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
  return {
    ...currentRule,
    ...currentExportOptions,
  };
}

function syncCurrentStepFromEditor() {
  if (currentStep === STEPS.mapping) {
    syncMappingsFromEditor();
  } else if (currentStep === STEPS.filters) {
    syncFiltersFromEditor();
    syncGroupByFromEditor();
  } else if (currentStep === STEPS.calculations) {
    syncCalculationsFromEditor();
  } else if (currentStep === STEPS.validation) {
    syncExportOptionsFromEditor();
  }
  updateRequiresConfirmation();
}

function syncMappingsFromEditor() {
  currentRule.field_mappings = Array.from(mappingList.querySelectorAll(".editor-card")).map((_, index) => ({
    logical_name: getInputValue("mapping-name", index),
    source_column: getSelectValue("mapping-source", index),
    confidence: Number(getInputValue("mapping-confidence", index) || 0),
    confirmed: getCheckboxValue("mapping-confirmed", index),
    reasoning: getInputValue("mapping-reasoning", index),
  }));
}

function syncFiltersFromEditor() {
  currentRule.filters = Array.from(filterList.querySelectorAll(".editor-card")).map((_, index) => ({
    field: getSelectValue("filter-field", index),
    operator: getSelectValue("filter-operator", index),
    value: getInputValue("filter-value", index),
  }));
}

function syncGroupByFromEditor() {
  currentRule.group_by = Array.from(groupByList.querySelectorAll(".editor-card"))
    .map((_, index) => getSelectValue("group-field", index))
    .filter(Boolean);
}

function syncCalculationsFromEditor() {
  currentRule.derived_fields = Array.from(derivedFieldList.querySelectorAll(".editor-card")).map((_, index) => {
    const previousField = currentRule.derived_fields[index] || { operands: [] };
    const operandRows = Array.from(derivedFieldList.querySelectorAll(`[data-parent-index='${index}'][data-operand-index]`));
    const operandIndexes = [...new Set(operandRows.map((item) => Number(item.dataset.operandIndex)))];
    return {
      name: getInputValue("derived-name", index),
      operation: getSelectValue("derived-operation", index),
      operands: operandIndexes.map((operandIndex) => {
        const previousOperand = previousField.operands?.[operandIndex] || {};
        const type = document.querySelector(
          `[data-kind='derived-operand-type'][data-parent-index='${index}'][data-operand-index='${operandIndex}']`
        )?.value || "field";
        const operand = {
          type,
          field: type === "literal"
            ? null
            : document.querySelector(
                `[data-kind='derived-operand-field'][data-parent-index='${index}'][data-operand-index='${operandIndex}']`
              )?.value || "",
          value: type === "literal"
            ? document.querySelector(
                `[data-kind='derived-operand-value'][data-index='${index}'][data-operand-index='${operandIndex}']`
              )?.value || null
            : null,
        };
        if (previousOperand.parser_profile && type === previousOperand.type) {
          operand.parser_profile = previousOperand.parser_profile;
        }
        if (previousOperand.target_unit && type === previousOperand.type) {
          operand.target_unit = previousOperand.target_unit;
        }
        return operand;
      }),
    };
  });

  syncAggregationsFromEditor();
}

function syncAggregationsFromEditor() {
  currentRule.aggregations = Array.from(aggregationList.querySelectorAll(".editor-card")).map((_, index) => ({
    name: getInputValue("aggregation-name", index),
    field: getSelectValue("aggregation-field", index),
    operation: getSelectValue("aggregation-operation", index),
  }));
}

function updateRequiresConfirmation() {
  currentRule.requires_confirmation = currentRule.field_mappings.some(
    (mapping) => !mapping.confirmed || !mapping.source_column || !mapping.logical_name
  );
}

function buildSelect(kind, index, options, currentValue, extraAttrs = {}) {
  const dedupedOptions = [...new Set(options.filter(Boolean))];
  if (currentValue && !dedupedOptions.includes(currentValue)) {
    dedupedOptions.unshift(currentValue);
  }
  if (!dedupedOptions.length) {
    dedupedOptions.push("");
  }

  const attrString = Object.entries(extraAttrs)
    .map(([key, value]) => `${key}="${escapeAttr(String(value))}"`)
    .join(" ");

  const optionMarkup = dedupedOptions
    .map((option) => {
      const selected = option === currentValue ? "selected" : "";
      return `<option value="${escapeAttr(option)}" ${selected}>${escapeHtml(option || "未选择")}</option>`;
    })
    .join("");

  return `<select data-kind="${kind}" data-index="${index}" ${attrString}>${optionMarkup}</select>`;
}

function getFieldReferenceOptions() {
  return [...new Set(currentRule.field_mappings.map((mapping) => mapping.logical_name).filter(Boolean))];
}

function getAggregationFieldOptions() {
  return [...new Set([
    ...getFieldReferenceOptions(),
    ...currentRule.derived_fields.map((item) => item.name).filter(Boolean),
  ])];
}

function getAvailableExtractFieldOptions() {
  return [...new Set([
    ...datasetColumns,
    ...getFieldReferenceOptions(),
    ...currentRule.derived_fields.map((item) => item.name).filter(Boolean),
  ])].filter(Boolean);
}

function buildAutoExtractFieldNames() {
  const derivedNames = new Set(currentRule.derived_fields.map((item) => item.name).filter(Boolean));
  const sourceFields = [];
  const derivedFields = [];

  const appendUnique = (target, value) => {
    if (value && !target.includes(value)) {
      target.push(value);
    }
  };

  currentRule.filters.forEach((item) => {
    appendUnique(derivedNames.has(item.field) ? derivedFields : sourceFields, item.field);
  });
  currentRule.group_by.forEach((fieldName) => {
    appendUnique(derivedNames.has(fieldName) ? derivedFields : sourceFields, fieldName);
  });
  currentRule.aggregations.forEach((metric) => {
    appendUnique(derivedNames.has(metric.field) ? derivedFields : sourceFields, metric.field);
  });
  currentRule.derived_fields.forEach((item) => {
    item.operands.forEach((operand) => {
      if (operand.type === "field" || operand.type === "extract_number") {
        appendUnique(derivedNames.has(operand.field) ? derivedFields : sourceFields, operand.field);
      }
    });
    appendUnique(derivedFields, item.name);
  });

  const available = new Set(getAvailableExtractFieldOptions());
  return [...sourceFields, ...derivedFields].filter((fieldName, index, items) => (
    fieldName && available.has(fieldName) && items.indexOf(fieldName) === index
  ));
}

function getLogicalFieldNames() {
  return [...new Set(currentRule.field_mappings.map((mapping) => mapping.logical_name).filter(Boolean))];
}

function getDerivedFieldNames() {
  return [...new Set(currentRule.derived_fields.map((item) => item.name).filter(Boolean))];
}

function inferExtractFieldKind(fieldKey) {
  if (getDerivedFieldNames().includes(fieldKey)) {
    return "derived_field";
  }
  if (getLogicalFieldNames().includes(fieldKey)) {
    return "logical_field";
  }
  return "source_column";
}

function normalizeExtractColumnConfig(column, index) {
  const fieldKey = column?.field_key || column?.fieldKey || "";
  return {
    field_key: fieldKey,
    field_kind: column?.field_kind || column?.fieldKind || inferExtractFieldKind(fieldKey),
    display_name: column?.display_name || column?.displayName || fieldKey,
    enabled: column?.enabled !== false,
    order: Number.isFinite(Number(column?.order)) ? Number(column.order) : index,
    source_status: column?.source_status || column?.sourceStatus || "available",
  };
}

function buildAvailableExtractColumnConfigs() {
  const autoFieldNames = buildAutoExtractFieldNames();
  const allFieldNames = [...new Set([
    ...autoFieldNames,
    ...datasetColumns,
    ...getLogicalFieldNames(),
    ...getDerivedFieldNames(),
  ])].filter(Boolean);

  return allFieldNames.map((fieldKey, index) => normalizeExtractColumnConfig({
    field_key: fieldKey,
    field_kind: inferExtractFieldKind(fieldKey),
    display_name: fieldKey,
    enabled: autoFieldNames.includes(fieldKey),
    order: index,
    source_status: "available",
  }, index));
}

function buildDefaultExtractColumnConfigs() {
  return buildAvailableExtractColumnConfigs();
}

function findAvailableExtractColumnMatch(config, availableColumns) {
  return availableColumns.find((candidate) => (
    candidate.field_kind === config.field_kind && candidate.field_key === config.field_key
  )) || availableColumns.find((candidate) => candidate.field_key === config.field_key) || null;
}

function reconcileExtractColumnConfigs() {
  const availableColumns = buildAvailableExtractColumnConfigs();
  const currentColumns = (
    (currentExportOptions.extract_column_configs?.length
      ? currentExportOptions.extract_column_configs
      : currentValidation?.extract_columns?.length
        ? currentValidation.extract_columns
        : []) || []
  ).map((column, index) => normalizeExtractColumnConfig(column, index));

  if (!currentColumns.length) {
    currentExportOptions.extract_column_configs = buildDefaultExtractColumnConfigs();
  } else {
    const mergedColumns = [];
    const usedKeys = new Set();

    currentColumns
      .sort((left, right) => left.order - right.order)
      .forEach((column, index) => {
        const matchedColumn = findAvailableExtractColumnMatch(column, availableColumns);
        const mergedColumn = normalizeExtractColumnConfig({
          ...(matchedColumn || column),
          field_key: column.field_key,
          field_kind: column.field_kind || matchedColumn?.field_kind,
          display_name: column.display_name || matchedColumn?.display_name || column.field_key,
          enabled: column.enabled !== false,
          order: index,
          source_status: matchedColumn ? (column.source_status === "missing" ? "available" : column.source_status || "available") : "missing",
        }, index);
        mergedColumns.push(mergedColumn);
        usedKeys.add(`${mergedColumn.field_kind}::${mergedColumn.field_key}`);
      });

    let nextOrder = mergedColumns.length;
    availableColumns.forEach((column) => {
      const key = `${column.field_kind}::${column.field_key}`;
      if (usedKeys.has(key)) {
        return;
      }
      mergedColumns.push(normalizeExtractColumnConfig({
        ...column,
        order: nextOrder,
        source_status: currentExportOptions.extract_template_id ? "new_untemplated" : "available",
      }, nextOrder));
      nextOrder += 1;
    });

    currentExportOptions.extract_column_configs = mergedColumns.map((column, index) => normalizeExtractColumnConfig({
      ...column,
      order: index,
    }, index));
  }

  const autoFieldNames = new Set(buildAutoExtractFieldNames());
  currentExportOptions.extra_extract_fields = currentExportOptions.extract_column_configs
    .filter((column) => column.enabled && column.source_status !== "missing" && !autoFieldNames.has(column.field_key))
    .map((column) => column.field_key);
}

function renderExtractTemplateControls() {
  if (!extractTemplateSelect) {
    return;
  }

  const selectedTemplateId = currentExportOptions.extract_template_id || extractTemplateSelect.value || "";
  extractTemplateSelect.innerHTML = [
    '<option value="">不套用提取模板</option>',
    ...extractTemplates.map((template) => {
      const selected = template.id === selectedTemplateId ? "selected" : "";
      return `<option value="${escapeAttr(template.id)}" ${selected}>${escapeHtml(template.name)}</option>`;
    }),
  ].join("");

  const activeTemplate = extractTemplates.find((template) => template.id === selectedTemplateId) || null;
  if (extractTemplateNameInput) {
    if (activeTemplate && (!extractTemplateNameInput.value || extractTemplateNameInput.dataset.boundTemplateId === activeTemplate.id)) {
      extractTemplateNameInput.value = activeTemplate.name || "";
      extractTemplateNameInput.dataset.boundTemplateId = activeTemplate.id;
    } else if (!activeTemplate && !currentExportOptions.extract_template_id) {
      extractTemplateNameInput.dataset.boundTemplateId = "";
    }
  }
  if (extractTemplateRememberInput) {
    extractTemplateRememberInput.checked = activeTemplate ? activeTemplate.remember_last_used !== false : true;
  }
  if (applyExtractTemplateButton) {
    applyExtractTemplateButton.disabled = !selectedTemplateId;
  }
  if (renameExtractTemplateButton) {
    renameExtractTemplateButton.disabled = !selectedTemplateId;
  }
  if (deleteExtractTemplateButton) {
    deleteExtractTemplateButton.disabled = !selectedTemplateId;
  }

  if (extractTemplateStatus) {
    const statusParts = [];
    const templateName = currentValidation?.extract_template_name || activeTemplate?.name;
    if (templateName) {
      statusParts.push(`当前提取模板：${templateName}`);
    }
    if (currentValidation?.extract_template_messages?.length) {
      statusParts.push(...currentValidation.extract_template_messages);
    } else if (extractTemplateFeedback) {
      statusParts.push(extractTemplateFeedback);
    }
    extractTemplateStatus.textContent = statusParts.join(" ");
  }
}

function getSortedExtractColumnConfigs() {
  return [...(currentExportOptions.extract_column_configs || [])]
    .map((column, index) => normalizeExtractColumnConfig(column, index))
    .sort((left, right) => left.order - right.order);
}

function updateExtractExtraFieldsFromConfigs() {
  const autoFieldNames = new Set(buildAutoExtractFieldNames());
  currentExportOptions.extra_extract_fields = getSortedExtractColumnConfigs()
    .filter((column) => column.enabled && column.source_status !== "missing" && !autoFieldNames.has(column.field_key))
    .map((column) => column.field_key);
}

function normalizeExtractColumnOrders(configs) {
  const enabledColumns = configs
    .filter((column) => column.enabled && column.source_status !== "missing")
    .sort((left, right) => left.order - right.order);
  const otherColumns = configs
    .filter((column) => !(column.enabled && column.source_status !== "missing"))
    .sort((left, right) => left.order - right.order);

  currentExportOptions.extract_column_configs = [...enabledColumns, ...otherColumns]
    .map((column, index) => normalizeExtractColumnConfig({ ...column, order: index }, index));
  updateExtractExtraFieldsFromConfigs();
}

async function applyExtractTemplateRecord(template, persistLastUsed = true) {
  currentExportOptions.extract_template_id = template.id;
  currentExportOptions.extract_column_configs = (template.columns || []).map((column, index) => normalizeExtractColumnConfig(column, index));
  if (extractTemplateNameInput) {
    extractTemplateNameInput.value = template.name || "";
    extractTemplateNameInput.dataset.boundTemplateId = template.id;
  }
  if (extractTemplateRememberInput) {
    extractTemplateRememberInput.checked = template.remember_last_used !== false;
  }

  reconcileExtractColumnConfigs();
  normalizeExtractColumnOrders(getSortedExtractColumnConfigs());
  currentValidation = null;
  executeButton.disabled = true;

  const missingCount = currentExportOptions.extract_column_configs.filter((column) => column.source_status === "missing").length;
  const newCount = currentExportOptions.extract_column_configs.filter((column) => column.source_status === "new_untemplated").length;
  const enabledCount = currentExportOptions.extract_column_configs.filter((column) => column.enabled && column.source_status !== "missing").length;
  extractTemplateFeedback = [
    `已套用提取模板：${template.name}`,
    `已启用 ${enabledCount} 个字段`,
    missingCount ? `跳过缺失字段 ${missingCount} 个` : "",
    newCount ? `发现未入模板字段 ${newCount} 个` : "",
  ].filter(Boolean).join("，");

  if (persistLastUsed) {
    if (extractTemplateRememberInput?.checked !== false) {
      await saveLastUsedExtractTemplate(template.id);
    } else if (lastUsedExtractTemplateId === template.id) {
      await saveLastUsedExtractTemplate(null);
    }
  }

  renderValidationReport();
}

function syncExportOptionsFromEditor() {
  currentExportOptions = {
    ...currentExportOptions,
    export_mode: exportModeSelect?.value || "summary_with_extract",
    extract_row_scope: extractRowScopeSelect?.value || "matched_only",
  };
  normalizeExtractColumnOrders(getSortedExtractColumnConfigs());
}

function handleExportOptionsChanged() {
  syncExportOptionsFromEditor();
  hasLocalExtractColumnEdits = true;
  currentValidation = null;
  executeButton.disabled = true;
  executeStatus.textContent = "导出设置已变更，请重新执行前检查。";
  renderValidationReport();
}

function setExtractColumnEnabled(fieldKind, fieldKey, enabled) {
  const configs = getSortedExtractColumnConfigs();
  const column = configs.find((item) => item.field_kind === fieldKind && item.field_key === fieldKey);
  if (!column || column.source_status === "missing") {
    return;
  }

  if (enabled) {
    const enabledColumns = configs.filter((item) => item.enabled && item.source_status !== "missing");
    column.enabled = true;
    column.order = enabledColumns.length;
  } else {
    column.enabled = false;
    if (editingExtractColumnId === getExtractColumnIdentity(fieldKind, fieldKey)) {
      editingExtractColumnId = null;
    }
  }

  normalizeExtractColumnOrders(configs);
}

function updateExtractColumnDisplayName(fieldKind, fieldKey, displayName) {
  const configs = getSortedExtractColumnConfigs();
  const column = configs.find((item) => item.field_kind === fieldKind && item.field_key === fieldKey);
  if (!column) {
    return;
  }
  column.display_name = displayName || fieldKey;
  currentExportOptions.extract_column_configs = configs.map((item, index) => normalizeExtractColumnConfig(item, index));
  updateExtractExtraFieldsFromConfigs();
  hasLocalExtractColumnEdits = true;
}

function removeSelectedExtractColumn(fieldKind, fieldKey) {
  if (editingExtractColumnId === getExtractColumnIdentity(fieldKind, fieldKey)) {
    editingExtractColumnId = null;
  }
  setExtractColumnEnabled(fieldKind, fieldKey, false);
  hasLocalExtractColumnEdits = true;
  currentValidation = null;
  executeButton.disabled = true;
  executeStatus.textContent = "提取字段已移除，请重新执行前检查。";
  renderValidationReport();
}

function renderValidationControls() {
  if (exportModeSelect) {
    exportModeSelect.value = currentExportOptions.export_mode;
  }
  if (extractRowScopeSelect) {
    extractRowScopeSelect.value = currentExportOptions.extract_row_scope;
  }
  reconcileExtractColumnConfigs();
  renderExtractTemplateControls();
  renderExtractFieldChoices();
}

function mountSelectedExtractPane() {
  if (!selectedExtractFields || !extractPreviewBody) {
    return;
  }
  const selectedPane = selectedExtractFields.closest(".extract-pane");
  const editorGrid = extractFieldChoices?.closest(".extract-editor-grid");
  if (selectedPane && !extractPreviewBody.contains(selectedPane)) {
    const paneTitle = selectedPane.querySelector("h4");
    const paneHint = selectedPane.querySelector(".muted");
    if (paneTitle) {
      paneTitle.textContent = "已选字段";
    }
    if (paneHint) {
      paneHint.textContent = "在这里直接拖拽排序，双击字段块即可编辑导出标题。";
    }
    extractPreviewBody.insertBefore(selectedPane, extractPreviewBody.firstChild?.nextSibling || extractPreviewBody.firstChild);
  }
  if (editorGrid) {
    editorGrid.classList.add("extract-editor-grid--single");
  }
  const availablePane = extractFieldChoices?.closest(".extract-pane");
  const availableTitle = availablePane?.querySelector("h4");
  const availableHint = availablePane?.querySelector(".muted");
  if (availableTitle) {
    availableTitle.textContent = "可用字段";
  }
  if (availableHint) {
    availableHint.textContent = "左侧只负责勾选启用，勾选后可在右侧直接拖拽排序。";
  }
}

function repairExtractValidationCopy() {
  const extractSettingsPanel = extractTemplateSelect?.closest(".panel");
  const extractHeading = extractSettingsPanel?.querySelector("h3");
  if (extractHeading) {
    extractHeading.textContent = "导出设置";
  }

  setLeadingText(extractTemplateSelect?.closest("label"), "提取模板");
  setLeadingText(extractTemplateNameInput?.closest("label"), "模板名称");
  setLeadingText(extractTemplateRememberInput?.closest("label"), "记住并自动套用");
  setLeadingText(exportModeSelect?.closest("label"), "导出内容");
  setLeadingText(extractRowScopeSelect?.closest("label"), "提取范围");

  if (extractTemplateNameInput) {
    extractTemplateNameInput.placeholder = "例如：对账提取列";
  }
  if (applyExtractTemplateButton) {
    applyExtractTemplateButton.textContent = "套用提取模板";
  }
  if (saveExtractTemplateButton) {
    saveExtractTemplateButton.textContent = "另存为提取模板";
  }
  if (renameExtractTemplateButton) {
    renameExtractTemplateButton.textContent = "重命名";
  }
  if (deleteExtractTemplateButton) {
    deleteExtractTemplateButton.textContent = "删除";
  }
  if (validateButton) {
    validateButton.textContent = "执行前检查";
  }
  if (executeButton) {
    executeButton.textContent = "执行并导出";
  }

  if (exportModeSelect?.options?.length >= 3) {
    exportModeSelect.options[0].text = "统计结果 + 提取表";
    exportModeSelect.options[1].text = "仅统计结果";
    exportModeSelect.options[2].text = "仅提取表";
  }
  if (extractRowScopeSelect?.options?.length >= 2) {
    extractRowScopeSelect.options[0].text = "按筛选后行";
    extractRowScopeSelect.options[1].text = "全部原始行";
  }

  const introCopy = Array.from(document.querySelectorAll(".wizard-step[data-step='validation'] .panel.inner-panel .muted"))
    .find((node) => node.textContent?.includes("琛ュ厖瀛楁") || node.textContent?.includes("补充"));
  if (introCopy) {
    introCopy.textContent = "左侧负责勾选字段，右侧概览区负责块状拖拽排序和标题编辑，顺序会直接用于预览和导出。";
  }

  setText(extractPreviewSectionTitle, "提取设置概览");
  setText(extractAutoFields?.closest(".pill-block")?.querySelector("strong"), "已选字段");
  setText(extractExtraFields?.closest(".pill-block")?.querySelector("strong"), "缺失或未入模板字段");
}

function renderExtractFieldChoices() {
  if (!extractFieldChoices || !selectedExtractFields) {
    return;
  }

  const columns = getSortedExtractColumnConfigs();
  extractFieldChoices.innerHTML = columns.map((column, index) => {
    const statusLabel = getExtractColumnStatusLabel(column.source_status);
    const statusClass = column.source_status === "missing"
      ? "is-missing"
      : column.source_status === "new_untemplated"
        ? "is-new"
        : "";
    return `
      <label
        class="extract-column-pool-row ${statusClass}"
        data-kind="extract-column-pool-row"
        data-index="${index}"
        data-field-key="${escapeAttr(column.field_key)}"
        data-field-kind="${escapeAttr(column.field_kind)}"
      >
        <input
          type="checkbox"
          data-kind="extract-column-enabled"
          data-field-key="${escapeAttr(column.field_key)}"
          data-field-kind="${escapeAttr(column.field_kind)}"
          ${column.enabled ? "checked" : ""}
          ${column.source_status === "missing" ? "disabled" : ""}
        >
        <span class="extract-column-pool-meta">
          <span class="extract-column-name">${escapeHtml(column.field_key)}</span>
          <span class="muted">${escapeHtml(getExtractColumnKindLabel(column.field_kind))}</span>
        </span>
        <span class="extract-column-status">${escapeHtml(statusLabel)}</span>
      </label>
    `;
  }).join("");

  const selectedColumns = columns.filter((column) => column.enabled && column.source_status !== "missing");
  selectedExtractFields.innerHTML = selectedColumns.length
    ? selectedColumns.map((column, index) => `
      <div
        class="extract-column-row extract-column-chip ${column.source_status === "new_untemplated" ? "is-new" : ""}"
        data-kind="selected-extract-column-row"
        data-index="${index}"
        data-field-key="${escapeAttr(column.field_key)}"
        data-field-kind="${escapeAttr(column.field_kind)}"
        draggable="true"
      >
        <button type="button" class="extract-column-drag extract-chip-drag" data-kind="extract-column-drag" data-index="${index}" title="拖动调整顺序">☰</button>
        <div
          class="extract-chip-body"
          data-kind="extract-chip-start-edit"
          data-field-key="${escapeAttr(column.field_key)}"
          data-field-kind="${escapeAttr(column.field_kind)}"
          title="${escapeAttr(buildExtractChipTitle(column))}"
        >
          ${editingExtractColumnId === getExtractColumnIdentity(column.field_kind, column.field_key)
            ? `
              <input
                class="extract-column-title-input extract-chip-input"
                data-kind="extract-chip-editor"
                data-field-key="${escapeAttr(column.field_key)}"
                data-field-kind="${escapeAttr(column.field_kind)}"
                value="${escapeAttr(column.display_name)}"
                placeholder="导出表头"
              >
            `
            : `<span class="extract-chip-label">${escapeHtml(column.display_name || column.field_key)}</span>`
          }
        </div>
        <button
          type="button"
          class="ghost extract-column-remove extract-chip-remove"
          data-kind="remove-selected-extract-column"
          data-field-key="${escapeAttr(column.field_key)}"
          data-field-kind="${escapeAttr(column.field_kind)}"
          title="移除字段"
        >×</button>
      </div>
    `).join("")
    : '<div class="editor-card compact muted">当前还没有启用字段，先从左侧勾选需要导出的字段。</div>';

  extractFieldChoices.querySelectorAll("[data-kind='extract-column-enabled']").forEach((checkbox) => {
    checkbox.addEventListener("change", (event) => {
      const input = event.currentTarget;
      setExtractColumnEnabled(input.dataset.fieldKind, input.dataset.fieldKey, input.checked);
      handleExportOptionsChanged();
    });
  });

  selectedExtractFields.querySelectorAll("[data-kind='extract-chip-start-edit']").forEach((chip) => {
    chip.addEventListener("dblclick", (event) => {
      const target = event.currentTarget;
      beginExtractChipEditing(target.dataset.fieldKind, target.dataset.fieldKey);
    });
  });

  selectedExtractFields.querySelectorAll("[data-kind='extract-chip-editor']").forEach((input) => {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        event.currentTarget.blur();
      }
      if (event.key === "Escape") {
        cancelExtractChipEditing();
      }
    });
    input.addEventListener("blur", (event) => {
      const target = event.currentTarget;
      commitExtractChipEditing(target.dataset.fieldKind, target.dataset.fieldKey, target.value);
    });
  });

  selectedExtractFields.querySelectorAll("[data-kind='remove-selected-extract-column']").forEach((button) => {
    button.addEventListener("click", (event) => {
      const target = event.currentTarget;
      removeSelectedExtractColumn(target.dataset.fieldKind, target.dataset.fieldKey);
    });
  });

  selectedExtractFields.querySelectorAll("[data-kind='selected-extract-column-row']").forEach((row) => {
    row.addEventListener("dragstart", (event) => handleExtractColumnDragStart(event, Number(row.dataset.index)));
    row.addEventListener("dragover", handleExtractColumnDragOver);
    row.addEventListener("drop", (event) => handleExtractColumnDrop(event, Number(row.dataset.index)));
  });

  const activeEditor = selectedExtractFields.querySelector("[data-kind='extract-chip-editor']");
  if (activeEditor) {
    requestAnimationFrame(() => {
      activeEditor.focus();
      activeEditor.select();
    });
  }
}

function getExtractColumnKindLabel(fieldKind) {
  return {
    source_column: "原始列",
    logical_field: "业务字段",
    derived_field: "派生字段",
  }[fieldKind] || fieldKind;
}

function getExtractColumnStatusLabel(sourceStatus) {
  return {
    available: "当前可用",
    missing: "模板字段缺失",
    new_untemplated: "未入模板",
  }[sourceStatus] || sourceStatus;
}

function handleExtractColumnDragStart(event, index) {
  dragExtractColumnIndex = index;
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", String(index));
}

function handleExtractColumnDragOver(event) {
  event.preventDefault();
  event.dataTransfer.dropEffect = "move";
}

function handleExtractColumnDrop(event, index) {
  event.preventDefault();
  const fromIndex = dragExtractColumnIndex ?? Number(event.dataTransfer.getData("text/plain"));
  if (!Number.isFinite(fromIndex) || fromIndex === index) {
    dragExtractColumnIndex = null;
    return;
  }
  moveExtractColumn(fromIndex, index);
  dragExtractColumnIndex = null;
}

function moveExtractColumn(fromIndex, toIndex) {
  const configs = getSortedExtractColumnConfigs();
  const enabledColumns = configs.filter((column) => column.enabled && column.source_status !== "missing");
  const otherColumns = configs.filter((column) => !(column.enabled && column.source_status !== "missing"));
  const [moved] = enabledColumns.splice(fromIndex, 1);
  enabledColumns.splice(toIndex, 0, moved);
  currentExportOptions.extract_column_configs = [...enabledColumns, ...otherColumns]
    .map((column, index) => normalizeExtractColumnConfig({ ...column, order: index }, index));
  updateExtractExtraFieldsFromConfigs();
  hasLocalExtractColumnEdits = true;
  currentValidation = null;
  executeButton.disabled = true;
  executeStatus.textContent = "提取字段顺序已变更，请重新执行前检查。";
  renderValidationReport();
}

function beginExtractChipEditing(fieldKind, fieldKey) {
  editingExtractColumnId = getExtractColumnIdentity(fieldKind, fieldKey);
  renderExtractFieldChoices();
}

function commitExtractChipEditing(fieldKind, fieldKey, displayName) {
  editingExtractColumnId = null;
  updateExtractColumnDisplayName(fieldKind, fieldKey, displayName);
  currentValidation = null;
  executeButton.disabled = true;
  executeStatus.textContent = "提取标题已变更，请重新执行前检查。";
  renderExtractFieldChoices();
  renderValidationReport();
}

function cancelExtractChipEditing() {
  editingExtractColumnId = null;
  renderExtractFieldChoices();
}

function getExtractColumnIdentity(fieldKind, fieldKey) {
  return `${fieldKind}::${fieldKey}`;
}

function buildExtractChipTitle(column) {
  return [
    `原字段：${column.field_key}`,
    `字段类型：${getExtractColumnKindLabel(column.field_kind)}`,
    `字段状态：${getExtractColumnStatusLabel(column.source_status)}`,
    "双击可编辑导出标题",
  ].join("｜");
}

function renderPills(container, values, emptyText) {
  if (!container) {
    return;
  }
  if (!values.length) {
    container.innerHTML = `<span class="muted">${escapeHtml(emptyText)}</span>`;
    return;
  }
  container.innerHTML = values.map((value) => `<span class="pill">${escapeHtml(value)}</span>`).join("");
}

function getExportModeLabel(mode) {
  return {
    summary_only: "仅统计结果",
    extract_only: "仅提取表",
    summary_with_extract: "统计结果 + 提取表",
  }[mode] || mode;
}

function getRowScopeLabel(scope) {
  return {
    matched_only: "按筛选后行",
    all_rows: "全部原始行",
  }[scope] || scope;
}

function getInputValue(kind, index) {
  return document.querySelector(`[data-kind='${kind}'][data-index='${index}']`)?.value || "";
}

function getSelectValue(kind, index) {
  return document.querySelector(`[data-kind='${kind}'][data-index='${index}']`)?.value || "";
}

function getCheckboxValue(kind, index) {
  return Boolean(document.querySelector(`[data-kind='${kind}'][data-index='${index}']`)?.checked);
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function escapeAttr(value) {
  return escapeHtml(value);
}

function setLeadingText(node, text) {
  if (!node) {
    return;
  }
  const firstTextNode = Array.from(node.childNodes).find((child) => child.nodeType === Node.TEXT_NODE);
  if (firstTextNode) {
    firstTextNode.textContent = text;
    return;
  }
  node.insertBefore(document.createTextNode(text), node.firstChild || null);
}

function setText(node, text) {
  if (node) {
    node.textContent = text;
  }
}

async function extractResponseError(response, fallbackMessage) {
  try {
    const payload = await response.json();
    if (payload?.detail) {
      return payload.detail;
    }
    if (payload?.message) {
      return payload.message;
    }
  } catch (error) {
    try {
      const text = await response.text();
      if (text) {
        return text;
      }
    } catch (innerError) {
      // ignore secondary parse failures and fall back below
    }
  }
  return fallbackMessage;
}

