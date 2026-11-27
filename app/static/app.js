"use strict";

(() => {
  const byId = (id) => document.getElementById(id);
  const integerFormat = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
  const dateFormat = new Intl.DateTimeFormat("pt-BR", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit"
  });
  const state = {
    productPage: 1, productPages: 1, movementPage: 1, movementPages: 1,
    query: "", stock: "all", movementKind: "", productRequest: 0,
    movementRequest: 0, summaryRequest: 0, editing: null, moving: null,
    productBusy: false, movementBusy: false, operation: null, toastTimer: null
  };

  class ApiError extends Error {
    constructor(message, status = 0, fields = []) {
      super(message);
      this.status = status;
      this.fields = fields;
    }
  }

  class FieldError extends Error {
    constructor(field, message) {
      super(message);
      this.fields = [{ field, message }];
    }
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  }

  function exactInteger(value) {
    if (typeof value === "string" && /^\d+$/.test(value)) return BigInt(value);
    if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) return BigInt(value);
    return null;
  }

  function formatInteger(value) {
    const integer = exactInteger(value);
    return integer === null ? "—" : integerFormat.format(integer);
  }

  function formatCents(value) {
    const cents = exactInteger(value);
    if (cents === null) return "—";
    return "R$ " + integerFormat.format(cents / 100n) + "," + (cents % 100n).toString().padStart(2, "0");
  }

  function centsInput(value) {
    const cents = exactInteger(value);
    if (cents === null) return "0,00";
    return (cents / 100n).toString() + "," + (cents % 100n).toString().padStart(2, "0");
  }

  function parseCents(value) {
    const match = String(value).trim().match(/^(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{1,2}))?$/);
    if (!match) throw new FieldError("unit_price_cents", "Use um valor como 25,90, com até duas casas decimais.");
    const cents = BigInt(match[1].replaceAll(".", "")) * 100n + BigInt((match[2] || "").padEnd(2, "0"));
    if (cents > 100000000n) throw new FieldError("unit_price_cents", "O valor máximo é R$ 1.000.000,00.");
    return Number(cents);
  }

  function parseQuantity(value, field, minimum = 0) {
    const text = String(value).trim();
    if (!/^\d+$/.test(text)) throw new FieldError(field, "Informe uma quantidade inteira.");
    const quantity = BigInt(text);
    if (quantity < BigInt(minimum) || quantity > 1000000n) {
      throw new FieldError(field, "Informe um inteiro entre " + minimum + " e 1.000.000.");
    }
    return Number(quantity);
  }

  async function api(path, method = "GET", body) {
    const options = { method, cache: "no-store", credentials: "same-origin", headers: { Accept: "application/json" } };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch {
      throw new ApiError("Não foi possível falar com a API. Confira o servidor local e tente novamente.");
    }
    let result;
    try {
      result = await response.json();
    } catch {
      throw new ApiError("A API retornou uma resposta inesperada. Tente novamente.", response.status);
    }
    if (!response.ok) {
      const error = result && result.error;
      throw new ApiError(
        error && error.message ? String(error.message) : "Não foi possível concluir a solicitação.",
        response.status,
        error && Array.isArray(error.fields) ? error.fields : []
      );
    }
    return result;
  }

  function setConnection(connected) {
    byId("connection-state").className = "connection-state " + (connected ? "connected" : "disconnected");
    byId("connection-label").textContent = connected ? "API local conectada" : "Falha ao atualizar";
  }

  function showToast(message) {
    clearTimeout(state.toastTimer);
    byId("toast-message").textContent = message;
    byId("toast").hidden = false;
    state.toastTimer = setTimeout(() => { byId("toast").hidden = true; }, 7000);
  }

  function clearFormErrors(form) {
    form.querySelectorAll(".field-error, .form-error").forEach((node) => {
      node.hidden = true;
      node.textContent = "";
    });
    form.querySelectorAll("[aria-invalid]").forEach((node) => node.removeAttribute("aria-invalid"));
  }

  function showFormError(form, error) {
    const message = form.querySelector(".form-error");
    message.textContent = error.message || "Revise os dados e tente novamente.";
    message.hidden = false;
    let firstField = null;
    (error.fields || []).forEach((problem) => {
      const name = String(problem.field || "").split(".").pop();
      const field = form.elements.namedItem(name);
      if (!(field instanceof HTMLElement)) return;
      const holder = field.closest(".field");
      const errorNode = holder && holder.querySelector(".field-error");
      field.setAttribute("aria-invalid", "true");
      if (errorNode) {
        errorNode.textContent = String(problem.message || "Revise este campo.");
        errorNode.hidden = false;
      }
      if (!firstField) firstField = field;
    });
    if (firstField) firstField.focus();
  }

  async function loadSummary() {
    const request = ++state.summaryRequest;
    byId("summary").setAttribute("aria-busy", "true");
    try {
      const data = await api("/api/summary");
      if (request !== state.summaryRequest) return;
      byId("stat-products").textContent = formatInteger(data.product_count);
      byId("stat-units").textContent = formatInteger(data.total_units);
      byId("stat-low").textContent = formatInteger(data.low_stock_count);
      byId("stat-value").textContent = formatCents(data.inventory_value_cents);
    } finally {
      if (request === state.summaryRequest) byId("summary").setAttribute("aria-busy", "false");
    }
  }

  function renderProduct(product) {
    const row = element("tr");
    const subject = element("td");
    const content = element("div", "product-cell-content");
    const monogram = element("span", "product-monogram", "▦");
    monogram.setAttribute("aria-hidden", "true");
    const identity = element("div");
    identity.append(element("strong", "product-name", product.name), element("span", "product-sku", product.sku));
    content.append(monogram, identity);
    subject.append(content);
    const balance = element("td");
    balance.dataset.label = "Saldo";
    const units = element("span", "stock-value", formatInteger(product.stock));
    units.append(element("span", "stock-unit", "un."));
    const status = product.stock_status === "zero" ? "zero" : product.stock_status === "low" ? "low" : "ok";
    const labels = { zero: "Sem estoque", low: "Estoque baixo", ok: "Em dia" };
    balance.append(units, element("span", "stock-badge stock-" + status, labels[status]));
    const price = element("td", "price-cell", formatCents(product.unit_price_cents));
    price.dataset.label = "Preço unitário";
    const actionsCell = element("td");
    const actions = element("div", "row-actions");
    const move = element("button", "button button-small button-soft", "Movimentar");
    move.type = "button";
    move.setAttribute("aria-label", "Movimentar " + product.name);
    move.addEventListener("click", () => openMovement(product));
    const edit = element("button", "icon-button", "✎");
    edit.type = "button";
    edit.title = "Editar produto";
    edit.setAttribute("aria-label", "Editar " + product.name);
    edit.addEventListener("click", () => openProduct(product));
    actions.append(move, edit);
    actionsCell.append(actions);
    row.append(subject, balance, price, actionsCell);
    return row;
  }

  async function loadProducts() {
    const request = ++state.productRequest;
    byId("products-region").setAttribute("aria-busy", "true");
    byId("products-error").hidden = true;
    const query = new URLSearchParams({
      q: state.query, stock: state.stock, page: String(state.productPage), page_size: "12"
    });
    try {
      const data = await api("/api/products?" + query.toString());
      if (request !== state.productRequest) return;
      if (!Array.isArray(data.items)) throw new ApiError("O catálogo retornou uma resposta inesperada.");
      state.productPage = data.page;
      state.productPages = Math.max(1, data.pages);
      byId("products-body").replaceChildren(...data.items.map(renderProduct));
      byId("products-count").textContent = formatInteger(data.total);
      const filtered = Boolean(state.query || state.stock !== "all");
      byId("product-result-label").textContent = formatInteger(data.total) + (data.total === 1 ? " produto encontrado" : " produtos encontrados");
      byId("clear-filters").hidden = !filtered;
      byId("products-region").hidden = data.items.length === 0;
      byId("products-empty").hidden = data.items.length !== 0;
      byId("products-empty-title").textContent = filtered ? "Nenhum produto com estes filtros." : "Seu estoque começa aqui.";
      byId("products-empty-description").textContent = filtered ? "Busque outro termo ou limpe os filtros para ver o catálogo." : "Cadastre um produto e registre a primeira entrada.";
      byId("empty-new-product").hidden = filtered;
      byId("product-pagination").hidden = state.productPages <= 1;
      byId("product-page-label").textContent = "Página " + state.productPage + " de " + state.productPages;
      byId("products-prev").disabled = state.productPage <= 1;
      byId("products-next").disabled = state.productPage >= state.productPages;
    } catch (error) {
      if (request === state.productRequest) {
        byId("products-error").textContent = error.message + " Os dados já exibidos podem estar desatualizados.";
        byId("products-error").hidden = false;
        byId("product-result-label").textContent = "Não foi possível atualizar o catálogo.";
        const placeholder = byId("products-body").querySelector(".loading-cell");
        if (placeholder) placeholder.textContent = "Catálogo indisponível. Use o botão de atualizar para tentar novamente.";
        setConnection(false);
      }
      throw error;
    } finally {
      if (request === state.productRequest) byId("products-region").setAttribute("aria-busy", "false");
    }
  }

  function renderMovement(movement) {
    const incoming = movement.kind === "in";
    const entry = element("li", "movement-entry " + (incoming ? "movement-in" : "movement-out"));
    const icon = element("span", "movement-icon", incoming ? "↙" : "↗");
    icon.setAttribute("aria-hidden", "true");
    const content = element("div", "movement-content");
    const top = element("div", "movement-top");
    top.append(
      element("span", "movement-type-label", incoming ? "ENTRADA" : "SAÍDA"),
      element("strong", "movement-quantity", (incoming ? "+" : "−") + formatInteger(movement.quantity) + " un.")
    );
    const details = element("div", "movement-details");
    const timestamp = element("time");
    const date = new Date(movement.created_at);
    if (!Number.isNaN(date.getTime())) {
      timestamp.dateTime = movement.created_at;
      timestamp.textContent = dateFormat.format(date);
    } else {
      timestamp.textContent = "Data indisponível";
    }
    details.append(timestamp, element("span", "", "Saldo: " + formatInteger(movement.balance_after) + " un."));
    content.append(top, element("strong", "movement-product", movement.product_name), details);
    if (movement.note) content.append(element("p", "movement-note", movement.note));
    entry.append(icon, content);
    return entry;
  }

  async function loadMovements() {
    const request = ++state.movementRequest;
    byId("movement-list").setAttribute("aria-busy", "true");
    byId("movements-error").hidden = true;
    const query = new URLSearchParams({ page: String(state.movementPage), page_size: "8" });
    if (state.movementKind) query.set("kind", state.movementKind);
    try {
      const data = await api("/api/movements?" + query.toString());
      if (request !== state.movementRequest) return;
      if (!Array.isArray(data.items)) throw new ApiError("O histórico retornou uma resposta inesperada.");
      state.movementPage = data.page;
      state.movementPages = Math.max(1, data.pages);
      byId("movement-list").replaceChildren(...data.items.map(renderMovement));
      byId("movements-empty").hidden = data.items.length !== 0;
      byId("movement-pagination").hidden = state.movementPages <= 1;
      byId("movement-page-label").textContent = "Página " + state.movementPage + " de " + state.movementPages;
      byId("movements-prev").disabled = state.movementPage <= 1;
      byId("movements-next").disabled = state.movementPage >= state.movementPages;
    } catch (error) {
      if (request === state.movementRequest) {
        byId("movements-error").textContent = error.message;
        byId("movements-error").hidden = false;
        const placeholder = byId("movement-list").querySelector(".history-placeholder");
        if (placeholder) placeholder.textContent = "Histórico indisponível no momento.";
        setConnection(false);
      }
      throw error;
    } finally {
      if (request === state.movementRequest) byId("movement-list").setAttribute("aria-busy", "false");
    }
  }

  async function refreshAll() {
    byId("refresh-products").disabled = true;
    const results = await Promise.allSettled([loadSummary(), loadProducts(), loadMovements()]);
    const failure = results.find((result) => result.status === "rejected");
    byId("global-error").hidden = !failure;
    if (failure) {
      byId("global-error-message").textContent = failure.reason.message || "Não foi possível atualizar todos os dados.";
    }
    setConnection(!failure);
    byId("refresh-products").disabled = false;
  }

  function openProduct(product = null) {
    if (state.productBusy) return;
    state.editing = product;
    const form = byId("product-form");
    form.reset();
    clearFormErrors(form);
    byId("product-dialog-title").textContent = product ? "Editar produto" : "Novo produto";
    byId("product-dialog-description").textContent = product
      ? "Atualize os dados do catálogo. O SKU e o histórico são preservados."
      : "Cadastre as informações básicas. O saldo inicial será zero.";
    byId("product-name").value = product ? product.name : "";
    byId("product-sku").value = product ? product.sku : "";
    byId("product-sku").disabled = Boolean(product);
    byId("product-price").value = centsInput(product ? product.unit_price_cents : 0);
    byId("product-min-stock").value = product ? String(product.min_stock) : "0";
    byId("save-product").textContent = product ? "Salvar alterações" : "Cadastrar produto";
    byId("product-dialog").showModal();
    byId("product-name").focus();
  }

  async function submitProduct(event) {
    event.preventDefault();
    if (state.productBusy) return;
    const form = event.currentTarget;
    clearFormErrors(form);
    let body;
    try {
      const name = byId("product-name").value.trim();
      if (name.length < 2 || name.length > 100) throw new FieldError("name", "O nome precisa ter de 2 a 100 caracteres.");
      body = {
        name,
        unit_price_cents: parseCents(byId("product-price").value),
        min_stock: parseQuantity(byId("product-min-stock").value, "min_stock")
      };
      if (!state.editing) {
        const sku = byId("product-sku").value.trim().toUpperCase();
        if (!/^[A-Z0-9][A-Z0-9._-]{1,31}$/.test(sku)) {
          throw new FieldError("sku", "Use de 2 a 32 caracteres: letras, números, ponto, hífen ou sublinhado.");
        }
        body.sku = sku;
      }
    } catch (error) {
      showFormError(form, error);
      return;
    }
    const editing = state.editing;
    state.productBusy = true;
    byId("save-product").disabled = true;
    byId("save-product").textContent = "Salvando…";
    byId("save-product").setAttribute("aria-busy", "true");
    try {
      await api(editing ? "/api/products/" + editing.id : "/api/products", editing ? "PATCH" : "POST", body);
      byId("product-dialog").close();
      showToast(editing ? "Produto atualizado." : "Produto cadastrado. Registre uma entrada para atualizar o saldo.");
      if (!editing) state.productPage = 1;
      await refreshAll();
    } catch (error) {
      showFormError(form, error);
    } finally {
      state.productBusy = false;
      byId("save-product").disabled = false;
      byId("save-product").removeAttribute("aria-busy");
      byId("save-product").textContent = editing ? "Salvar alterações" : "Cadastrar produto";
    }
  }

  function openMovement(product) {
    if (state.movementBusy) return;
    state.moving = product;
    state.operation = null;
    byId("movement-form").reset();
    clearFormErrors(byId("movement-form"));
    byId("movement-product-name").textContent = product.name;
    byId("movement-product-sku").textContent = product.sku;
    byId("movement-current-stock").textContent = formatInteger(product.stock) + " un.";
    updateMovementPreview();
    byId("movement-dialog").showModal();
    byId("movement-quantity").focus();
    byId("movement-quantity").select();
  }

  function updateMovementPreview() {
    if (!state.moving) return;
    const kind = byId("movement-form").elements.namedItem("kind").value;
    const rawQuantity = byId("movement-quantity").value;
    const quantity = /^\d+$/.test(rawQuantity) ? Number(rawQuantity) : NaN;
    const valid = Number.isSafeInteger(quantity) && quantity >= 1 && quantity <= 1000000;
    const next = valid ? state.moving.stock + (kind === "in" ? quantity : -quantity) : null;
    const insufficient = next !== null && next < 0;
    byId("balance-preview").classList.toggle("insufficient", insufficient);
    byId("movement-next-stock").textContent = insufficient ? "Saldo insuficiente" : next === null ? "—" : formatInteger(next) + " un.";
    byId("note-count").textContent = byId("movement-note").value.length + " / 500";
    if (!state.movementBusy) byId("save-movement").textContent = kind === "in" ? "Confirmar entrada" : "Confirmar saída";
  }

  function newRequestId() {
    if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
    // Localhost is a secure context. The fallback also uses cryptographic randomness.
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" + hex.slice(12, 16) + "-" + hex.slice(16, 20) + "-" + hex.slice(20);
  }

  async function submitMovement(event) {
    event.preventDefault();
    if (state.movementBusy || !state.moving) return;
    const form = event.currentTarget;
    clearFormErrors(form);
    let body;
    try {
      body = {
        product_id: state.moving.id,
        kind: form.elements.namedItem("kind").value,
        quantity: parseQuantity(byId("movement-quantity").value, "quantity", 1),
        note: byId("movement-note").value.trim()
      };
      if (body.note.length > 500) throw new FieldError("note", "Use no máximo 500 caracteres.");
      const signature = JSON.stringify(body);
      if (!state.operation || state.operation.signature !== signature) {
        state.operation = { signature, requestId: newRequestId() };
      }
      body.request_id = state.operation.requestId;
    } catch (error) {
      showFormError(form, error);
      return;
    }
    state.movementBusy = true;
    byId("save-movement").disabled = true;
    byId("save-movement").textContent = "Registrando…";
    byId("save-movement").setAttribute("aria-busy", "true");
    try {
      const result = await api("/api/movements", "POST", body);
      byId("movement-dialog").close();
      state.operation = null;
      state.movementPage = 1;
      showToast(result.replayed ? "Movimentação já registrada. Nenhuma unidade foi duplicada." : "Movimentação registrada. Saldo atualizado.");
      await refreshAll();
    } catch (error) {
      showFormError(form, error);
    } finally {
      state.movementBusy = false;
      byId("save-movement").disabled = false;
      byId("save-movement").removeAttribute("aria-busy");
      updateMovementPreview();
    }
  }

  function handled(promise) {
    // Loaders already expose failures in their visible error region.
    promise.catch(() => {});
  }

  byId("new-product").addEventListener("click", () => openProduct());
  byId("empty-new-product").addEventListener("click", () => openProduct());
  byId("product-form").addEventListener("submit", submitProduct);
  byId("movement-form").addEventListener("submit", submitMovement);
  byId("refresh-products").addEventListener("click", refreshAll);
  byId("retry-all").addEventListener("click", refreshAll);
  byId("dismiss-toast").addEventListener("click", () => { byId("toast").hidden = true; });
  byId("product-filters").addEventListener("submit", (event) => {
    event.preventDefault();
    state.query = byId("search-query").value.trim();
    state.stock = byId("stock-filter").value;
    state.productPage = 1;
    handled(loadProducts());
  });
  byId("clear-filters").addEventListener("click", () => {
    byId("product-filters").reset();
    state.query = "";
    state.stock = "all";
    state.productPage = 1;
    handled(loadProducts());
  });
  byId("movement-kind-filter").addEventListener("change", (event) => {
    state.movementKind = event.target.value;
    state.movementPage = 1;
    handled(loadMovements());
  });
  [["products-prev", -1], ["products-next", 1]].forEach(([id, step]) => {
    byId(id).addEventListener("click", () => {
      state.productPage = Math.max(1, Math.min(state.productPages, state.productPage + step));
      handled(loadProducts());
    });
  });
  [["movements-prev", -1], ["movements-next", 1]].forEach(([id, step]) => {
    byId(id).addEventListener("click", () => {
      state.movementPage = Math.max(1, Math.min(state.movementPages, state.movementPage + step));
      handled(loadMovements());
    });
  });
  document.querySelectorAll("[data-close]").forEach((button) => {
    button.addEventListener("click", () => {
      const id = button.dataset.close;
      if (id === "product-dialog" ? state.productBusy : state.movementBusy) return;
      byId(id).close();
    });
  });
  ["product-dialog", "movement-dialog"].forEach((id) => {
    byId(id).addEventListener("cancel", (event) => {
      if (id === "product-dialog" ? state.productBusy : state.movementBusy) event.preventDefault();
    });
  });
  byId("movement-form").addEventListener("input", () => {
    state.operation = null;
    updateMovementPreview();
  });
  ["product-form", "movement-form"].forEach((id) => {
    byId(id).addEventListener("input", (event) => {
      event.target.removeAttribute("aria-invalid");
      const holder = event.target.closest(".field");
      const error = holder && holder.querySelector(".field-error");
      if (error) error.hidden = true;
    });
  });
  byId("product-sku").addEventListener("blur", (event) => {
    event.target.value = event.target.value.trim().toUpperCase();
  });
  refreshAll();
})();
