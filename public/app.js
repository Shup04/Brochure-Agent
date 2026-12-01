const $ = (selector) => document.querySelector(selector);
const MAX_REQUEST = 4_250_000;
const MAX_DOCUMENTS = 10;
const MAX_PHOTOS = 30;
const SLOT_COUNT = 11;
const numberRange = (count) => Array.from({ length: count }, (_, i) => i + 1);

const documents = [];
const photos = [];
let slots = Array(SLOT_COUNT).fill(null);
let draft = {};
let hasDraft = false;
let authorization = "";
let resumeUpload;
let busy = false;
let edited = false;
let fieldLimits = {};
let layoutIssues = {};
let draftWarnings = [];

const groups = [
  ["Cover", [
    ["address", "Street address (required)"], ["headline", "Headline"],
    ["beds_baths", "Beds and baths", "e.g. 3 Bedrooms & 2 Baths"],
    ["price", "Asking price", "e.g. Asking $750,000"],
    ["mls", "MLS number", "Include the MLS label"],
  ]],
  ["Property description", numberRange(11).map(n => [`summary_${n}`, `Description line ${n}`])],
  ["Property details", [
    ["location", "Location"], ["style", "Style"], ["heating", "Heating"], ["fireplace", "Fireplace"],
    ...numberRange(2).map(n => [`parking_${n}`, `Parking line ${n}`]),
    ...numberRange(8).map(n => [`includes_${n}`, `Included item ${n}`]),
    ["taxes", "Taxes"], ["age", "Age"],
  ]],
  ["Rooms and measurements", [
    ...[9, 6].flatMap((count, i) => [
      [`level_${i + 1}`, `Level ${i + 1} heading`, "e.g. Main (1,500 sq. ft.)"],
      ...numberRange(count).map(n => [`room_${i + 1}_${n}`, `Level ${i + 1}, room ${n}`, "Room name | dimensions"]),
    ]),
    ["total", "Total area", "e.g. Total (2,500 sq. ft.)"],
  ]],
];

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function message(text = "", error = false) {
  const notice = $("#notice"), failure = $("#failure");
  notice.hidden = true;
  failure.hidden = true;
  if (text) {
    const target = error ? failure : notice;
    target.textContent = text;
    target.hidden = false;
    if (error) target.focus();
  }
}

async function work(label, action) {
  if (busy) return;
  busy = true;
  const panel = $("#materials").hidden ? $("#review") : $("#materials");
  const trigger = document.activeElement;
  panel.inert = true;
  panel.setAttribute("aria-busy", "true");
  message(label);
  let affectedInput;
  try {
    await action();
  } catch (error) {
    if (error.fieldIssues) {
      layoutIssues = error.fieldIssues;
      validateEditor();
      updateWarnings();
      affectedInput = document.querySelector("#editor [aria-invalid=true]");
    }
    message(error.message || "Please try again.", true);
  } finally {
    panel.inert = false;
    panel.removeAttribute("aria-busy");
    busy = false;
    if (affectedInput) focusField(affectedInput);
    else if (!panel.hidden && trigger?.isConnected && !$("#failure").matches(":focus")) trigger.focus();
  }
}

function showMaterials() {
  $("#materials").hidden = false;
  $("#review").hidden = true;
  $("#heading").textContent = "Create a brochure";
  $("#intro-text").textContent = "Gather your listing materials, then review the copy before downloading your Word brochure.";
  $("#step-materials").setAttribute("aria-current", "step");
  $("#step-review").removeAttribute("aria-current");
  $("#generate").textContent = hasDraft ? "Draft again with AI" : "Draft with AI";
  $("#manual").textContent = hasDraft ? "Return to review" : "Enter details manually";
  $("#heading").focus();
  message();
}

function showReview() {
  $("#materials").hidden = true;
  $("#review").hidden = false;
  $("#heading").textContent = "Review your brochure";
  $("#intro-text").textContent = "Check the facts, wording and photo order. Empty spaces stay blank in the Word file.";
  $("#step-review").setAttribute("aria-current", "step");
  $("#step-materials").removeAttribute("aria-current");
  buildEditor();
  updateWarnings();
  hasDraft = true;
  $("#heading").focus();
  message();
}

function fileList(kind) {
  const isPhoto = kind === "photos";
  const selected = isPhoto ? photos : documents;
  const list = isPhoto ? $("#photo-list") : $("#document-list");
  list.replaceChildren();
  for (const item of selected) {
    const row = element("li");
    if (isPhoto) {
      const img = element("img");
      img.src = item.url;
      img.alt = "";
      img.loading = "lazy";
      row.append(img);
    }
    const name = element("span", "filename", item.file.name);
    const remove = element("button", "remove", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `Remove ${item.file.name}`);
    remove.onclick = () => {
      const removed = selected.indexOf(item);
      selected.splice(removed, 1);
      if (isPhoto) {
        URL.revokeObjectURL(item.url);
        slots.forEach((photo, i) => {
          if (photo === item) {
            slots[i] = null;
            if (i) {
              draft[`caption_${i}`] = "";
              delete layoutIssues[`caption_${i}`];
            }
          }
        });
      }
      fileList(kind);
      const next = list.children[Math.min(removed, list.children.length - 1)];
      (next?.querySelector("button") ?? $(`#choose-${kind}`)).focus();
    };
    row.append(name, remove);
    list.append(row);
  }
}

function addFiles(kind, incoming) {
  if (busy) return;
  const isPhoto = kind === "photos";
  const selected = isPhoto ? photos : documents;
  const max = isPhoto ? MAX_PHOTOS : MAX_DOCUMENTS;
  const pattern = isPhoto ? /\.(jpe?g|png|webp)$/i : /\.(pdf|docx|eml|txt)$/i;
  const failures = [];
  for (const file of incoming) {
    if (!pattern.test(file.name)) {
      failures.push(`Unsupported file type for ${file.name}.`);
      continue;
    }
    if (selected.some(item => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified)) continue;
    if (selected.length >= max) {
      failures.push(`You can select up to ${max} ${isPhoto ? "photos" : "documents"}.`);
      break;
    }
    selected.push({ file, url: isPhoto ? URL.createObjectURL(file) : null });
  }
  fileList(kind);
  message(failures.join(" "), failures.length > 0);
}

for (const kind of ["documents", "photos"]) {
  const picker = $(`#${kind}`), drop = $(`#${kind}-drop`);
  $(`#choose-${kind}`).onclick = () => picker.click();
  picker.onchange = () => { addFiles(kind, picker.files); picker.value = ""; };
  drop.ondragover = (event) => { event.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (event) => {
    event.preventDefault();
    drop.classList.remove("over");
    addFiles(kind, event.dataTransfer.files);
  };
}

// Allocate a small per-image budget for vision, then prepare fresh print images from the originals on export.
async function compactPhoto(item, maxSide, byteBudget) {
  const image = new Image();
  image.src = item.url;
  try { await image.decode(); } catch { throw new Error(`Could not open ${item.file.name}. Choose a JPG, PNG or WebP photo.`); }
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, maxSide / Math.max(image.width, image.height));
  let width = Math.max(1, Math.round(image.width * scale));
  let height = Math.max(1, Math.round(image.height * scale));
  for (let attempt = 0; attempt < 7; attempt++) {
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(image, 0, 0, width, height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", attempt === 0 ? .88 : .8));
    if (!blob) throw new Error(`Could not prepare ${item.file.name}. Try saving a smaller copy.`);
    if (blob.size <= byteBudget) return blob;
    const shrink = Math.min(.85, .95 * Math.sqrt(byteBudget / blob.size));
    width = Math.max(1, Math.round(width * shrink));
    height = Math.max(1, Math.round(height * shrink));
  }
  throw new Error("These materials are too large for one upload. Remove a document or choose fewer photos.");
}

async function attachPhotos(form, selected, maxSide) {
  // Covers the multipart boundaries, filenames and headers for all supported inputs.
  const overhead = 65_536;
  let remaining = MAX_REQUEST - overhead;
  for (const value of form.values()) remaining -= typeof value === "string" ? new Blob([value]).size : value.size;
  if (remaining < selected.length * 8000) {
    throw new Error("These documents are too large for one upload. Paste their text, or use smaller files and try again.");
  }
  for (let i = 0; i < selected.length; i++) {
    const item = selected[i];
    const jpeg = await compactPhoto(item, maxSide, Math.floor(remaining / (selected.length - i)));
    form.append("photos", jpeg, `photo-${i + 1}.jpg`);
    remaining -= jpeg.size;
  }
}

function showAccessError(text) {
  $("#access-error").textContent = text;
  $("#access-error").hidden = !text;
}

function openWorkspace() {
  $("#access-form").hidden = true;
  $("#listing").hidden = false;
}

$("#access-form").onsubmit = async event => {
  event.preventDefault();
  const button = $("#access-form button");
  if (button.disabled) return;
  button.disabled = true;
  showAccessError("");
  const input = $("#passphrase");
  const bytes = new TextEncoder().encode(":" + input.value);
  const header = "Basic " + btoa(Array.from(bytes, byte => String.fromCharCode(byte)).join(""));
  try {
    const response = await fetch("/api/access", { method: "POST", headers: { Authorization: header } });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      showAccessError(response.status === 401 ? "That office password didn’t match. Try again." :
        payload.error || "The workspace could not verify the password. Try again.");
      input.focus();
      input.select();
      return;
    }
    authorization = header;
    input.value = "";
    openWorkspace();
    if (resumeUpload) {
      resumeUpload();
      resumeUpload = undefined;
    } else {
      $("#notes").focus();
    }
  } catch {
    showAccessError("The workspace could not reach the server. Check your connection and try again.");
  } finally {
    button.disabled = false;
  }
};

async function post(path, form) {
  while (true) {
    let response;
    try {
      response = await fetch(path, { method: "POST", headers: authorization ? { Authorization: authorization } : {}, body: form });
    } catch { throw new Error("The workspace could not reach the server. Check your connection and try again."); }
    if (response.status === 401) {
      authorization = "";
      $("#listing").hidden = true;
      $("#access-form").hidden = false;
      showAccessError("Enter the current office password to finish this step.");
      $("#passphrase").focus();
      await new Promise(resolve => { resumeUpload = resolve; });
      continue;
    }
    if (response.ok) return response;
    const payload = await response.json().catch(() => ({}));
    if (response.status === 413) throw new Error(payload.error || "The upload is too large. Paste the document text or choose smaller files.");
    const error = new Error(payload.error || `The request could not finish (${response.status}). Try again.`);
    if (response.status === 422 && payload.field_issues) error.fieldIssues = payload.field_issues;
    throw error;
  }
}

$("#generate").onclick = () => {
  if (edited && !window.confirm("Replace your reviewed draft with a new AI draft?")) return;
  work("Preparing your listing materials…", async () => {
    const notes = $("#notes").value.trim();
    if (!notes && !documents.length) throw new Error("Paste property notes or add a listing document to draft with AI. You can also enter details manually.");
    const form = new FormData();
    form.set("notes", notes);
    documents.forEach(({ file }) => form.append("documents", file));
    await attachPhotos(form, photos, 900);
    message("Drafting brochure copy and arranging the photos. This can take a minute…");
    const result = await (await post("/api/draft", form)).json();
    if (!result.draft || !Array.isArray(result.photo_order)) throw new Error("The server returned an incomplete draft. Try again or enter details manually.");
    draft = result.draft;
    slots = Array.from({ length: SLOT_COUNT }, (_, i) => photos[result.photo_order[i]] ?? null);
    edited = false;
    draftWarnings = result.warnings || [];
    layoutIssues = result.field_issues || {};
    showReview();
  });
};

$("#manual").onclick = () => {
  if (!hasDraft) slots = Array.from({ length: SLOT_COUNT }, (_, i) => photos[i] ?? null);
  showReview();
};
$("#back").onclick = showMaterials;

function section(title, open = false) {
  const details = element("details");
  details.open = open;
  const grid = element("div", "field-grid");
  details.append(element("summary", "", title), grid);
  $("#fields").append(details);
  return grid;
}

function focusField(input) {
  input.closest("details").open = true;
  input.focus();
}

function validateEditor() {
  for (const input of document.querySelectorAll("[data-field]")) input.dispatchEvent(new Event("change"));
}

function updateWarnings() {
  const list = $("#warnings ul");
  list.replaceChildren(...draftWarnings.map(warning => element("li", "", warning)));
  for (const input of document.querySelectorAll("[data-field]")) {
    const issue = layoutIssues[input.dataset.field];
    if (!issue) continue;
    const item = element("li");
    const jump = element("button", "issue-link", issue);
    jump.type = "button";
    jump.onclick = () => focusField(input);
    item.append(jump);
    list.append(item);
  }
  $("#warnings").hidden = list.children.length === 0;
}

function clearIssuesFor(name) {
  // All description bullets share a cell. Editing any one of them can fix its height.
  const shared = name.startsWith("summary_");
  const cleared = Object.keys(layoutIssues).filter(key => key === name || (shared && key.startsWith("summary_")));
  if (!cleared.length) return;
  cleared.forEach(key => delete layoutIssues[key]);
  validateEditor();
  updateWarnings();
  message();
}

function field(name, label, placeholder) {
  const long = /^(summary_|caption_|headline)/.test(name);
  const wrapper = element("label", long || name === "address" ? "wide" : "", label);
  const input = element(long ? "textarea" : "input");
  input.dataset.field = name;
  if (long) input.rows = 2;
  if (name === "address") input.required = true;
  input.value = draft[name] || "";
  if (placeholder) input.placeholder = placeholder;
  const hint = element("span", "field-hint");
  hint.id = `hint-${name}`;
  input.setAttribute("aria-describedby", hint.id);
  function validate() {
    const limit = fieldLimits[name], length = Array.from(input.value).length;
    const over = limit && length > limit;
    let error = "";
    if (over) error = `Shorten this text by ${length - limit} characters to fit the template.`;
    else if (/[\u0000-\u001f\u007f]/u.test(input.value)) error = "Use a single line of text in this space.";
    else if (name === "address" && input.value && !input.value.trim()) error = "Enter the street address.";
    if (!error && layoutIssues[name]) error = layoutIssues[name];
    input.setCustomValidity(error);
    hint.textContent = error;
    if (error) input.setAttribute("aria-invalid", "true");
    else input.removeAttribute("aria-invalid");
  }
  input.onchange = validate;
  input.oninput = () => {
    draft[name] = input.value;
    edited = true;
    clearIssuesFor(name);
    validate();
  };
  validate();
  wrapper.append(input, hint);
  return wrapper;
}

function buildEditor() {
  $("#fields").replaceChildren();
  for (const [title, entries] of groups) {
    const grid = section(title, title === "Cover");
    entries.forEach(([name, label, placeholder]) => grid.append(field(name, label, placeholder)));
  }
  const grid = section("Photos and captions");
  grid.append(element("p", "hint", "Choose a photo for each position. Selecting a photo used elsewhere swaps the two positions."));
  fillPhotoSlots(grid);
}

function fillPhotoSlots(grid, focusPosition) {
  grid.querySelectorAll(".slot").forEach(node => node.remove());
  for (let i = 0; i < SLOT_COUNT; i++) {
    const current = slots[i];
    const row = element("div", "slot");
    const top = element("div", "slot-top");
    if (current) {
      const img = element("img", "slot-thumb");
      img.alt = "";
      img.src = current.url;
      top.append(img);
    }
    const label = element("label", "", i === 0 ? "Cover photo" : `Inside photo ${i}`);
    const picker = element("select");
    picker.add(new Option("Leave this space blank", ""));
    photos.forEach((item, index) => picker.add(new Option(item.file.name, index)));
    picker.value = current ? String(photos.indexOf(current)) : "";
    picker.onchange = () => {
      const next = picker.value === "" ? null : photos[Number(picker.value)];
      const other = next ? slots.indexOf(next) : -1;
      const caption = other > 0 ? draft[`caption_${other}`] || "" : "";
      if (other >= 0) {
        slots[other] = current;
        if (other > 0) draft[`caption_${other}`] = i > 0 ? draft[`caption_${i}`] || "" : "";
      }
      slots[i] = next;
      if (i) draft[`caption_${i}`] = caption;
      edited = true;
      delete layoutIssues[`caption_${i}`];
      delete layoutIssues[`caption_${other}`];
      fillPhotoSlots(grid, i);
      updateWarnings();
    };
    label.append(picker);
    top.append(label);
    row.append(top);
    if (i) row.append(field(`caption_${i}`, `Caption ${i}`));
    grid.append(row);
    if (focusPosition === i) picker.focus();
  }
}

$("#editor").noValidate = true;
$("#editor").onsubmit = event => {
  event.preventDefault();
  const fields = Array.from(document.querySelectorAll("[data-field]"));
  const invalid = fields.find(input => !input.validity.valid);
  if (invalid) {
    focusField(invalid);
    invalid.reportValidity();
    return;
  }
  work("Preparing your Word brochure…", async () => {
    const form = new FormData();
    form.set("draft", JSON.stringify(draft));
    const positions = slots.flatMap((item, index) => item ? [index] : []);
    form.set("photo_slots", JSON.stringify(positions));
    await attachPhotos(form, positions.map(i => slots[i]), 1800);
    const response = await post("/api/render", form);
    const blob = await response.blob();
    const link = element("a");
    const name = (draft.address || "Property").replace(/[<>:"/\\|?*\x00-\x1f]/g, "").slice(0, 90).trim() || "Property";
    link.download = `${name} brochure.docx`;
    const url = URL.createObjectURL(blob);
    link.href = url;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    $("#new-brochure").hidden = false;
    message("Your Word brochure is ready. Open the downloaded file to review it before printing.");
  });
};

$("#new-brochure").onclick = () => {
  if (!window.confirm("Clear these listing materials and start a new brochure?")) return;
  photos.forEach(item => URL.revokeObjectURL(item.url));
  photos.length = 0;
  documents.length = 0;
  slots = Array(SLOT_COUNT).fill(null);
  draft = {};
  layoutIssues = {};
  draftWarnings = [];
  hasDraft = false;
  edited = false;
  $("#notes").value = "";
  $("#warnings").hidden = true;
  $("#warnings ul").replaceChildren();
  $("#fields").replaceChildren();
  $("#new-brochure").hidden = true;
  fileList("documents");
  fileList("photos");
  showMaterials();
};

fetch("/api/template").then(async response => {
  if (response.ok) {
    const template = await response.json();
    if (template.password_required === false) openWorkspace();
    fieldLimits = template.field_limits || {};
    validateEditor();
  }
}).catch(() => {}); // The render endpoint also validates all fields.
