(() => {
  const $ = (id) => document.getElementById(id);
  const api = (path) => {
    const token = localStorage.getItem("layglot-token");
    if (!token) return path;
    return path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(token);
  };
  let info = null;
  let source = null;
  let job = null;

  async function fetchJSON(path, opts) {
    const res = await fetch(api(path), opts);
    if (res.status === 401) {
      const token = prompt("This Layglot server needs an access token:");
      if (token) { localStorage.setItem("layglot-token", token.trim()); return fetchJSON(path, opts); }
      throw new Error("An access token is needed for this server.");
    }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || res.statusText);
    return body;
  }

  async function loadInfo() {
    info = await fetchJSON("/api/info");
    $("target").textContent = info.target_name;
    $("meta").textContent = `Model: ${info.model}` + (info.ocr ? " · OCR on" : " · OCR off");
    $("limit").textContent = `PDF files up to ${info.max_upload_mb} MB. Files stay on this server.`;
    document.querySelectorAll(".trans figcaption").forEach((el) => (el.textContent = info.target_name));
  }

  // Drop zone
  const drop = $("drop");
  drop.addEventListener("click", () => $("file").click());
  $("pick").addEventListener("click", (e) => { e.stopPropagation(); $("file").click(); });
  $("file").addEventListener("change", () => $("file").files[0] && upload($("file").files[0]));
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) upload(f); });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => { e.preventDefault(); if (!$("job").hidden && e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });

  // Toolbar
  document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
    $("job").classList.toggle("only-translated", b.dataset.view === "translated");
  }));
  $("cancel").addEventListener("click", async () => {
    if (job) await fetchJSON(`/api/jobs/${job.id}`, { method: "DELETE" }).catch(() => {});
  });
  $("again").addEventListener("click", () => { reset(); $("file").value = ""; $("file").click(); });

  function reset() {
    if (source) source.close();
    job = null;
    $("job").hidden = true;
    $("drop").hidden = false;
    $("pages").innerHTML = "";
    $("notes").hidden = true;
    $("notes").innerHTML = "";
  }

  function setStatus(text, error = false) {
    $("status").textContent = text;
    $("status").classList.toggle("error", error);
  }

  async function upload(file) {
    if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") { alert("Please choose a PDF file."); return; }
    reset();
    $("drop").hidden = true;
    $("job").hidden = false;
    $("docname").textContent = file.name;
    $("download").hidden = true;
    $("again").hidden = true;
    $("cancel").hidden = false;
    $("bar").style.width = "0%";
    setStatus("Uploading…");
    const form = new FormData();
    form.append("file", file);
    try {
      job = await fetchJSON("/api/jobs", { method: "POST", body: form });
    } catch (err) {
      setStatus(err.message, true);
      $("again").hidden = false;
      $("cancel").hidden = true;
      return;
    }
    buildPages(job.pages);
    listen(job.id);
  }

  const pageEls = new Map();
  function buildPages(count) {
    pageEls.clear();
    const tpl = $("page-tpl");
    for (let i = 1; i <= count; i++) {
      const el = tpl.content.firstElementChild.cloneNode(true);
      el.querySelector(".num").textContent = `Page ${i} of ${count}`;
      el.querySelector(".orig img").src = api(`/api/jobs/${job.id}/pages/${i}/original.png`);
      el.querySelector(".trans img").src = api(`/api/jobs/${job.id}/pages/${i}/original.png`);
      if (info) el.querySelector(".trans figcaption").textContent = info.target_name;
      $("pages").appendChild(el);
      pageEls.set(i, el);
    }
  }

  function pageState(n, label, veil) {
    const el = pageEls.get(n);
    if (!el) return;
    if (label !== undefined) el.querySelector(".state").textContent = label;
    if (veil !== undefined) el.querySelector(".veil span").textContent = veil;
  }

  function listen(id) {
    let total = job.pages;
    let done = 0;
    source = new EventSource(api(`/api/jobs/${id}/events`));
    source.onmessage = (msg) => {
      const e = JSON.parse(msg.data);
      switch (e.type) {
        case "queued": setStatus("Waiting for a free worker…"); break;
        case "start":
          total = e.selected.length;
          setStatus(`Translating ${total} page${total === 1 ? "" : "s"} with ${e.translator}`);
          break;
        case "page_start": {
          const el = pageEls.get(e.page);
          el.querySelector(".trans").classList.add("active");
          pageState(e.page, "Reading the page…", "Reading the page…");
          if ($("follow").checked) el.scrollIntoView({ behavior: "smooth", block: "start" });
          break;
        }
        case "page_analyzed": {
          const parts = [`${e.blocks} text block${e.blocks === 1 ? "" : "s"}`];
          if (e.scanned) parts.push("scanned page");
          else if (e.ocr_blocks) parts.push(`${e.ocr_blocks} in pictures`);
          pageState(e.page, parts.join(", "), "Translating…");
          break;
        }
        case "page_progress":
          if (e.total) pageState(e.page, undefined, `Translating ${e.done} of ${e.total}`);
          break;
        case "page_done": {
          done = e.position;
          const el = pageEls.get(e.page);
          const fig = el.querySelector(".trans");
          const img = fig.querySelector("img");
          img.onload = () => { fig.classList.remove("pending", "active"); fig.classList.add("fresh"); };
          img.src = api(`/api/jobs/${id}/pages/${e.page}/translated.png?v=${Date.now()}`);
          el.querySelector(".state").textContent = `Done in ${e.seconds}s · ${e.blocks} blocks` + (e.scanned ? " · scanned" : "");
          $("bar").style.width = `${Math.round((done / total) * 100)}%`;
          setStatus(`Translated ${done} of ${total} pages`);
          break;
        }
        case "page_error":
          pageState(e.page, e.message, "Left as it was");
          break;
        case "warning":
          $("notes").hidden = false;
          $("notes").insertAdjacentHTML("beforeend", `<div></div>`);
          $("notes").lastElementChild.textContent = e.message;
          break;
        case "done":
          source.close();
          $("bar").style.width = "100%";
          setStatus(`Finished in ${e.seconds}s · ${e.translated_pages} pages, ${e.blocks} blocks (${e.ocr_blocks} read by OCR)`);
          $("download").href = api(`/api/jobs/${id}/result.pdf`);
          $("download").hidden = false;
          $("again").hidden = false;
          $("cancel").hidden = true;
          break;
        case "error":
        case "cancelled":
          source.close();
          setStatus(e.type === "cancelled" ? "Stopped." : e.message, e.type === "error");
          document.querySelectorAll(".trans.pending").forEach((f) => f.classList.remove("active"));
          document.querySelectorAll(".trans.pending .veil span").forEach((s) => (s.textContent = "Not translated"));
          $("again").hidden = false;
          $("cancel").hidden = true;
          break;
      }
    };
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) setStatus("Lost the connection to the server.", true);
    };
  }

  loadInfo().catch((err) => { $("meta").textContent = err.message; });
})();
