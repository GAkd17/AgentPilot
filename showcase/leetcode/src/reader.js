// The statement has its own lifetime. Stepping, editing and switching runtimes
// must leave the reader (including its scroll position) alone.
const reader = get("reader"), statementBody = get("statement"), readSize = get("read-size");
const hasStatements = !!root.querySelector("script[data-statement-key]");
if (!hasStatements) {
  reader.classList.add("link-only");
  reader.querySelector(".aa-reading-tools").hidden = true;
  statementBody.hidden = true;
}
const statementFiles = new Map();
const statementTags = new Set("p strong b code ul ol li pre sup sub div span em a br img table thead tbody tr th td".split(" "));
let currentStatement = "";

function loadStatement(key) {
  if (statementFiles.has(key)) return statementFiles.get(key);
  const embedded = root.querySelector('script[data-statement-key="' + key + '"]');
  if (!embedded) throw Error("Missing statement");
  const request = get("app").unpack(embedded.textContent).then(JSON.parse);
  statementFiles.set(key, request);
  return request;
}

function statementFragment(data) {
  // Parse the original HTML inertly. Keep its text nodes, including the line
  // breaks in preformatted examples, without adopting remote scripts or styles.
  const template = document.createElement("template");
  template.innerHTML = data.content;
  function copy(node, parent) {
    if (node.nodeType === Node.TEXT_NODE) {
      parent.append(document.createTextNode(node.data));
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.localName;
    if (["script", "style", "iframe", "object", "svg", "template"].includes(tag)) return;
    const element = statementTags.has(tag) ? document.createElement(tag) : parent;
    if (element !== parent) {
      if (tag === "p" && !node.children.length && !node.textContent.trim())
        element.classList.add("aa-space");
      for (const name of ["example", "example-io", "example-block"])
        if (node.classList.contains(name)) element.classList.add(name);
      if (tag === "a" && /^https?:\/\//i.test(node.getAttribute("href") || "")) {
        element.href = node.getAttribute("href");
        element.target = "_blank";
        element.rel = "noopener noreferrer";
      }
      if (tag === "img") {
        const src = data.images[node.getAttribute("src")];
        if (!/^data:image\/(?:jpeg|png|gif);base64,/.test(src)) throw Error("Missing diagram");
        element.src = src;
        element.alt = node.getAttribute("alt") || "";
        if (/^\d+(?:\.\d+)?px$/.test(node.style.width)) element.style.width = node.style.width;
      }
      parent.append(element);
    }
    for (const child of node.childNodes) copy(child, element);
  }
  const fragment = document.createDocumentFragment();
  for (const child of template.content.childNodes) copy(child, fragment);
  return fragment;
}

function argumentNames() {
  if (lesson.structured) return lesson.fields;
  return lesson.target === undefined ? [lesson.argument] : [lesson.argument, lesson.targetName ?? "target"];
}

// Only consume the literals in the input section. Output and explanation stay
// in the reader. Nothing from the source document is evaluated as code.
function parseExample(body) {
  const fields = argumentNames(), values = new Map();
  let rest = body.replace(/\u00a0/g, " ").trim();
  while (rest) {
    const named = rest.match(/^(\w+)\s*=\s*/);
    let key = named ? named[1] : fields[values.size];
    if (lesson.id === 21 && /^l[12]$/.test(key)) key = "list" + key[1];
    if (!key || values.has(key) ||
        !(fields.includes(key) || lesson.id === 160 && key === "intersectVal")) return;
    rest = rest.slice(named?.[0].length ?? 0);
    // Nested arrays can include commas and newlines. Design problems have
    // two consecutive arrays, one for method names and one for arguments.
    let depth = 0, quote = "", end = 0;
    for (; end < rest.length; end++) {
      const ch = rest[end];
      if (quote) {
        if (ch === "\\") end++;
        else if (ch === quote) quote = "";
      } else if (ch === '"' || ch === "'") quote = ch;
      else if (ch === "[") depth++;
      else if (ch === "]") depth--;
      if (!depth && !quote && /[,，\s]/.test(rest[end+1] ?? " ")) break;
    }
    if (depth || quote) return;
    const literal = rest.slice(0,end+1).replace(/'([a-zA-Z0-9])'/g, '"$1"');
    try { values.set(key, JSON.parse(literal)); }
    catch { return; }
    rest = rest.slice(end+1).replace(/^\s*[,，]?\s*/, "");
  }
  if (fields.some(k => !values.has(k))) return;
  const args = fields.map(k => [k, values.get(k)]);
  const raw = lesson.structured && fields.length > 1 ? Object.fromEntries(args) : args[0][1];
  return {raw:JSON.stringify(raw), target:lesson.structured ? undefined : args[1]?.[1]};
}

function selectStatementInput() {
  const buttons = statementBody.querySelectorAll("[data-sample]");
  if (!buttons.length) return;
  let value, target;
  try {
    const parsed = JSON.parse(input.value), fields = argumentNames();
    const arg = lesson.structured && fields.length > 1
      ? Object.fromEntries(fields.map(k => [k, parsed[k]]))
      : parsed?.[fields[0]] ?? parsed;
    value = JSON.stringify(arg);
    if (lesson.target !== undefined) target = String(parsed?.[fields[1]] ?? targetField.value.trim());
  } catch {} // A partial edit has no selected example.
  for (const button of buttons)
    button.setAttribute("aria-pressed", String(button.dataset.sample === value && button.dataset.sampleTarget === target));
}

function bindStatementInputs() {
  for (const line of statementBody.querySelectorAll("pre, p")) {
    const body = line.textContent.split(/输出|Output/)[0].trimEnd();
    const match = body.match(/^\s*(?:Input|输入)(?:\s*[:：]\s*|\s+)([\s\S]+)$/);
    if (!match) continue;
    const parsed = parseExample(match[1]);
    if (!parsed) continue;
    // Preserve the original strong/code nodes and all line breaks, including
    // preformatted blocks that contain the input, output and explanation.
    const walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
    let end = body.length, node;
    while ((node = walker.nextNode()) && end > node.length) end -= node.length;
    if (!node) continue;
    const range = document.createRange();
    range.setStart(line, 0);
    if (end === node.length) {
      while (node.parentNode !== line && !node.nextSibling) node = node.parentNode;
      range.setEndAfter(node);
    } else range.setEnd(node, end);
    const button = document.createElement("button");
    button.dataset.sample = parsed.raw;
    if (parsed.target !== undefined) button.dataset.sampleTarget = parsed.target;
    button.type = "button";
    button.title = problemLanguage === "zh" ? "用这个输入运行当前代码" : "Run your code on this input";
    button.append(range.extractContents());
    line.prepend(button);
  }
  selectStatementInput();
}

statementBody.addEventListener("click", event => {
  const button = event.target.closest("[data-sample]");
  if (!button) return;
  flushEdit();
  input.value = button.dataset.sample;
  if (button.dataset.sampleTarget !== undefined) targetField.value = button.dataset.sampleTarget;
  selectStatementInput();
  invalidate();
  start();
});

function updateReaderSize() {
  const expanded = reader.classList.contains("expanded");
  readSize.setAttribute("aria-expanded", String(expanded));
  readSize.title = problemLanguage === "zh"
    ? (expanded ? "收起题面" : "展开题面")
    : (expanded ? "Restore statement size" : "Expand statement");
  readSize.setAttribute("aria-label", readSize.title);
}

readSize.addEventListener("click", () => {
  reader.classList.toggle("expanded");
  updateReaderSize();
});

async function showProblem() {
  const key = lesson.id + "." + problemLanguage;
  if (key === currentStatement) return;
  currentStatement = key;
  if (query.has("problem") || query.has("lang")) {
    const url = new URL(location.href);
    url.searchParams.set("problem", lesson.id);
    url.searchParams.set("lang", problemLanguage);
    if (url.href !== location.href) history.replaceState(history.state, "", url);
  }
  const zh = problemLanguage === "zh", link = get("problem-link");
  link.href = "https://" + (zh ? "leetcode.cn" : "leetcode.com") + "/problems/" + lesson.slug + "/";
  link.title = zh ? "查看原题" : "Open on LeetCode";
  reader.lang = zh ? "zh-Hans" : "en";
  get("title").textContent = lesson.id + ". " + (zh ? lesson.zh : lesson.title);
  if (!hasStatements) return;
  updateReaderSize();
  get("difficulty").textContent = "";
  statementBody.setAttribute("aria-busy", "true");
  statementBody.replaceChildren();
  statementBody.scrollTop = 0;
  try {
    const data = await loadStatement(key);
    if (currentStatement !== key) return;
    if (data.id !== lesson.id || data.slug !== lesson.slug || data.language !== problemLanguage ||
        !data.title || !data.content) throw Error("Statement mismatch");
    statementBody.replaceChildren(statementFragment(data));
    get("title").textContent = data.id + ". " + data.title;
    get("difficulty").textContent = data.difficulty;
    bindStatementInputs();
  } catch {
    statementFiles.delete(key);
    if (currentStatement !== key) return;
    currentStatement = "";
    const original = link.cloneNode(false);
    original.removeAttribute("data-problem-link");
    original.textContent = link.title;
    statementBody.replaceChildren(original);
  } finally {
    if (currentStatement === key || !currentStatement) statementBody.setAttribute("aria-busy", "false");
  }
}
