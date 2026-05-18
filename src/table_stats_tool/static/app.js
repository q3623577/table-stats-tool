const STEPS = {
  upload: 0,
  template: 1,
  mapping: 2,
  filters: 3,
  calculations: 4,
  validation: 5,
};

const STEP_NAMES = ["upload", "template", "mapping", "filters", "calculations", "validation"];

let datasetId = null;
let datasetColumns = [];
let currentRule = createEmptyRule();
let currentValidation = null;
let currentStep = STEPS.upload;

const fileInput = document.getElementById("fileInput");
const uploadButton = document.getElementById("uploadButton");
const uploadStatus = document.getElementById("uploadStatus");
const previewColumns = document.getElementById("previewColumns");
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
const blockingIssues = document.getElementById("blockingIssues");
const warningIssues = document.getElementById("warningIssues");
const validationStats = document.getElementById("validationStats");
const validationPreviewTable = document.getElementById("validationPreviewTable");
const validationSummaryTable = document.getElementById("validationSummaryTable");
const validationDerivedTable = document.getElementById("validationDerivedTable");

loadSettings();
loadTemplates();
renderPreview([], []);
renderRuleEditor();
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
    currentValidation = null;
    uploadStatus.textContent = `已上传 ${payload.filename}`;
    showUploadedPreview(payload);
  } catch (error) {
    uploadStatus.textContent = `上传失败：${error.message || "请稍后重试"}`;
  } finally {
    uploadButton.disabled = false;
  }
});

saveSettingsButton.addEventListener("click", async () => {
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
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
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
  currentValidation = null;
  templateNameInput.value = "";
  wizardStatus.textContent = "已切换到空白规则，请从字段映射开始配置。";
  renderRuleEditor();
  renderValidationReport();
  goToStep(STEPS.mapping);
});

addMappingButton.addEventListener("click", () => {
  syncRuleFromEditor();
  currentRule.field_mappings.push(createEmptyMapping());
  renderRuleEditor();
});

addFilterButton.addEventListener("click", () => {
  syncRuleFromEditor();
  currentRule.filters.push({ field: "", operator: "equals", value: "" });
  renderRuleEditor();
});

addGroupButton.addEventListener("click", () => {
  syncRuleFromEditor();
  currentRule.group_by.push("");
  renderRuleEditor();
});

addDerivedFieldButton.addEventListener("click", () => {
  syncRuleFromEditor();
  currentRule.derived_fields.push(createEmptyDerivedField());
  renderRuleEditor();
});

addAggregationButton.addEventListener("click", () => {
  syncRuleFromEditor();
  currentRule.aggregations.push({ name: "", field: "", operation: "sum" });
  renderRuleEditor();
});

validateButton.addEventListener("click", async () => {
  if (!datasetId) {
    executeStatus.textContent = "请先上传表格。";
    return;
  }
  if (!canEnterStep(STEPS.validation)) {
    executeStatus.textContent = "请先完成字段映射，并至少配置一个分组字段和一个聚合指标。";
    return;
  }

  syncRuleFromEditor();
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
  validateButton.disabled = true;
  executeButton.disabled = true;
  executeStatus.textContent = "正在执行前检查...";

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
    renderValidationReport();
    executeButton.disabled = payload.blocking_errors.length > 0;
    executeStatus.textContent = payload.blocking_errors.length
      ? "存在阻断错误，请先修复后再导出。"
      : "执行前检查通过，可以导出结果。";
  } catch (error) {
    executeStatus.textContent = `执行前检查失败：${error.message || "请稍后重试"}`;
  } finally {
    validateButton.disabled = false;
  }
});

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
  currentRule.dataset_id = datasetId;
  currentRule.natural_language_request = "";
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
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "统计结果.xlsx";
    anchor.click();
    URL.revokeObjectURL(url);

    const stats = currentValidation.stats || {};
    executeStatus.textContent =
      `导出完成。命中 ${stats.matched_rows || 0} 行，过滤 ${stats.filtered_out_rows || 0} 行，输出 ${stats.group_count || 0} 个分组。`;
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
      listItem.innerHTML = `
        <div class="template-meta">
          <strong>${escapeHtml(template.name)}</strong>
          ${badge}
          <span class="muted">${escapeHtml((template.group_by || []).join(" + ") || "未设置分组字段")}</span>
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

function goToStep(stepIndex) {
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

  syncRuleFromEditor();
  if (stepIndex <= STEPS.calculations) {
    return areMappingsReady();
  }

  return areMappingsReady() && currentRule.group_by.length > 0 && currentRule.aggregations.length > 0;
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
  if (!rows.length) {
    previewTable.innerHTML = "";
    return;
  }
  previewTable.innerHTML = buildTableMarkup(columns, rows);
}

function showUploadedPreview(payload) {
  wizardStatus.textContent = "文件已上传，请先检查预览；确认无误后再进入下一步选择模板。";
  renderPreview(payload.columns || [], payload.preview_rows || []);
  renderRuleEditor();
  renderValidationReport();
  goToStep(STEPS.upload);
}

function renderRuleEditor() {
  renderMappings();
  renderFilters();
  renderGroupBy();
  renderDerivedFields();
  renderAggregations();
}

function renderValidationReport() {
  const report = currentValidation || {
    blocking_errors: [],
    warnings: [],
    preview_rows: [],
    derived_field_samples: [],
    summary_preview: [],
    stats: {},
  };

  renderIssueList(blockingIssues, report.blocking_errors, "目前没有阻断错误。", "is-danger");
  renderIssueList(warningIssues, report.warnings, "目前没有警告。", "is-warning");
  renderStats(report.stats || {});
  renderTable(validationPreviewTable, report.preview_rows || []);
  renderTable(validationSummaryTable, report.summary_preview || []);
  renderTable(validationDerivedTable, report.derived_field_samples || []);
}

function renderIssueList(container, issues, emptyText, className) {
  container.className = `issue-list ${className}`;
  if (!issues.length) {
    container.innerHTML = `<li class="muted">${escapeHtml(emptyText)}</li>`;
    return;
  }
  container.innerHTML = issues.map((issue) => `<li>${escapeHtml(issue)}</li>`).join("");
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
      syncRuleFromEditor();
      currentRule.field_mappings.splice(Number(button.dataset.index), 1);
      renderRuleEditor();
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
      syncRuleFromEditor();
      currentRule.filters.splice(Number(button.dataset.index), 1);
      renderRuleEditor();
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
      syncRuleFromEditor();
      currentRule.group_by.splice(Number(button.dataset.index), 1);
      renderRuleEditor();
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
      syncRuleFromEditor();
      currentRule.derived_fields[Number(button.dataset.index)].operands.push({
        type: "field",
        field: getFieldReferenceOptions()[0] || "",
        value: null,
      });
      renderRuleEditor();
    });
  });

  derivedFieldList.querySelectorAll("[data-action='remove-operand']").forEach((button) => {
    button.addEventListener("click", () => {
      syncRuleFromEditor();
      const parentIndex = Number(button.dataset.index);
      const operandIndex = Number(button.dataset.operandIndex);
      currentRule.derived_fields[parentIndex].operands.splice(operandIndex, 1);
      renderRuleEditor();
    });
  });

  derivedFieldList.querySelectorAll("[data-action='remove-derived']").forEach((button) => {
    button.addEventListener("click", () => {
      syncRuleFromEditor();
      currentRule.derived_fields.splice(Number(button.dataset.index), 1);
      renderRuleEditor();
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
      syncRuleFromEditor();
      currentRule.aggregations.splice(Number(button.dataset.index), 1);
      renderRuleEditor();
    });
  });
}

function syncRuleFromEditor() {
  currentRule.field_mappings = Array.from(mappingList.querySelectorAll(".editor-card")).map((_, index) => ({
    logical_name: getInputValue("mapping-name", index),
    source_column: getSelectValue("mapping-source", index),
    confidence: Number(getInputValue("mapping-confidence", index) || 0),
    confirmed: getCheckboxValue("mapping-confirmed", index),
    reasoning: getInputValue("mapping-reasoning", index),
  }));

  currentRule.filters = Array.from(filterList.querySelectorAll(".editor-card")).map((_, index) => ({
    field: getSelectValue("filter-field", index),
    operator: getSelectValue("filter-operator", index),
    value: getInputValue("filter-value", index),
  }));

  currentRule.group_by = Array.from(groupByList.querySelectorAll(".editor-card"))
    .map((_, index) => getSelectValue("group-field", index))
    .filter(Boolean);

  currentRule.derived_fields = Array.from(derivedFieldList.querySelectorAll(".editor-card")).map((_, index) => {
    const operandRows = Array.from(derivedFieldList.querySelectorAll(`[data-parent-index='${index}'][data-operand-index]`));
    const operandIndexes = [...new Set(operandRows.map((item) => Number(item.dataset.operandIndex)))];
    return {
      name: getInputValue("derived-name", index),
      operation: getSelectValue("derived-operation", index),
      operands: operandIndexes.map((operandIndex) => {
        const type = document.querySelector(
          `[data-kind='derived-operand-type'][data-parent-index='${index}'][data-operand-index='${operandIndex}']`
        )?.value || "field";
        return {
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
      }),
    };
  });

  currentRule.aggregations = Array.from(aggregationList.querySelectorAll(".editor-card")).map((_, index) => ({
    name: getInputValue("aggregation-name", index),
    field: getSelectValue("aggregation-field", index),
    operation: getSelectValue("aggregation-operation", index),
  }));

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
