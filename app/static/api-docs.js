"use strict";

(() => {
  const list = document.getElementById("endpoint-list");
  const errorBox = document.getElementById("schema-error");

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  }

  function resolve(schema, spec, seen = new Set()) {
    if (!schema || typeof schema !== "object") return {};
    if (!schema.$ref || !schema.$ref.startsWith("#/") || seen.has(schema.$ref)) return schema;
    seen.add(schema.$ref);
    const path = schema.$ref.slice(2).split("/").map((part) => part.replaceAll("~1", "/").replaceAll("~0", "~"));
    let target = spec;
    for (const key of path) target = target && target[key];
    return target ? resolve(target, spec, seen) : schema;
  }

  function schemaType(schema, spec) {
    const value = resolve(schema, spec);
    if (value.enum) return value.enum.map((entry) => JSON.stringify(entry)).join(" | ");
    if (value.anyOf) return value.anyOf.map((entry) => schemaType(entry, spec)).join(" | ");
    if (value.oneOf) return value.oneOf.map((entry) => schemaType(entry, spec)).join(" | ");
    if (value.type === "array") return "array<" + schemaType(value.items, spec) + ">";
    return value.type || (value.properties ? "object" : "schema");
  }

  function description(schema, spec, supplied) {
    const value = resolve(schema, spec);
    const parts = [];
    if (supplied || value.description) parts.push(supplied || value.description);
    if (value.format) parts.push("Formato: " + value.format + ".");
    if (value.minimum !== undefined) parts.push("Mínimo: " + value.minimum + ".");
    if (value.maximum !== undefined) parts.push("Máximo: " + value.maximum + ".");
    if (value.exclusiveMinimum !== undefined) parts.push("Maior que " + value.exclusiveMinimum + ".");
    if (value.minLength !== undefined) parts.push("Mínimo de " + value.minLength + " caracteres.");
    if (value.maxLength !== undefined) parts.push("Máximo de " + value.maxLength + " caracteres.");
    if (value.pattern) parts.push("Padrão: " + value.pattern + ".");
    if (value.default !== undefined && value.default !== null && value.default !== "") {
      parts.push("Padrão: " + JSON.stringify(value.default) + ".");
    }
    return parts.join(" ") || "Consulte os detalhes na especificação OpenAPI.";
  }

  function schemaTable(rows, spec) {
    const table = element("table", "schema-table");
    const head = element("thead");
    const heading = element("tr");
    ["Campo", "Tipo", "Observações"].forEach((name) => {
      const cell = element("th", "", name);
      cell.scope = "col";
      heading.append(cell);
    });
    head.append(heading);
    const body = element("tbody");
    rows.forEach((row) => {
      const line = element("tr");
      const name = element("td");
      name.append(element("code", "", row.name));
      if (row.required) name.append(element("span", "required-label", "obrigatório"));
      const type = element("td");
      type.append(element("code", "", schemaType(row.schema, spec)));
      line.append(name, type, element("td", "", description(row.schema, spec, row.description)));
      body.append(line);
    });
    table.append(head, body);
    return table;
  }

  function renderEndpoint(path, method, operation, pathItem, spec) {
    const card = element("details", "endpoint");
    const summary = element("summary");
    summary.append(
      element("span", "endpoint-method method-" + method, method.toUpperCase()),
      element("span", "endpoint-path", path)
    );
    const body = element("div", "endpoint-body");
    if (operation.summary) body.append(element("h3", "", operation.summary));
    if (operation.description) body.append(element("p", "endpoint-description", operation.description));
    const parameters = [...(pathItem.parameters || []), ...(operation.parameters || [])]
      .map((parameter) => resolve(parameter, spec));
    if (parameters.length) {
      body.append(element("h3", "", "Parâmetros"));
      body.append(schemaTable(parameters.map((parameter) => ({
        name: parameter.name,
        required: parameter.required,
        schema: parameter.schema,
        description: (parameter.in ? "Local: " + parameter.in + ". " : "") + (parameter.description || "")
      })), spec));
    }
    const request = resolve(operation.requestBody, spec);
    const jsonBody = request.content && request.content["application/json"];
    if (jsonBody) {
      const schema = resolve(jsonBody.schema, spec);
      body.append(element("h3", "", request.required ? "Corpo JSON obrigatório" : "Corpo JSON"));
      if (schema.properties) {
        const required = new Set(schema.required || []);
        body.append(schemaTable(Object.entries(schema.properties).map(([name, property]) => ({
          name, required: required.has(name), schema: property
        })), spec));
      } else {
        body.append(element("p", "endpoint-description", "Tipo de entrada: " + schemaType(schema, spec) + "."));
      }
    }
    const responses = Object.entries(operation.responses || {});
    if (responses.length) {
      body.append(element("h3", "", "Respostas documentadas"));
      const responseList = element("ul", "response-list");
      responses.forEach(([status, response]) => {
        const resolved = resolve(response, spec);
        responseList.append(element("li", "", status + " · " + (resolved.description || "Resposta")));
      });
      body.append(responseList);
    }
    card.append(summary, body);
    return card;
  }

  async function load() {
    try {
      const response = await fetch("/api/openapi.json", {
        cache: "no-store", headers: { Accept: "application/json" }
      });
      if (!response.ok) throw new Error("A especificação está indisponível no momento.");
      const spec = await response.json();
      if (!spec.paths || typeof spec.paths !== "object") throw new Error("A especificação retornada não possui endpoints.");
      const endpoints = [];
      Object.entries(spec.paths).forEach(([path, pathItem]) => {
        if (!path.startsWith("/api/")) return;
        ["get", "post", "patch", "put", "delete"].forEach((method) => {
          if (pathItem[method]) endpoints.push(renderEndpoint(path, method, pathItem[method], pathItem, spec));
        });
      });
      list.replaceChildren(...endpoints);
      document.getElementById("endpoint-count").textContent = String(endpoints.length);
      if (!endpoints.length) list.append(element("p", "schema-loading", "Nenhum endpoint de API foi encontrado na especificação."));
    } catch (error) {
      list.replaceChildren();
      errorBox.textContent = error.message || "Não foi possível consultar o OpenAPI local. Confira se o servidor está em execução.";
      errorBox.hidden = false;
    } finally {
      list.setAttribute("aria-busy", "false");
    }
  }

  load();
})();
