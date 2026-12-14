"use strict";

// Render the authenticated original in a single scrollable column.
async function renderResumePages(file, container, signal) {
  const pdfjs = await import("../vendor/pdfjs/legacy/build/pdf.min.mjs");
  if (signal.aborted) return;
  const assets = new URL("vendor/pdfjs/", document.baseURI);
  pdfjs.GlobalWorkerOptions.workerSrc = new URL("legacy/build/pdf.worker.min.mjs", assets).href;
  const data = new Uint8Array(await file.arrayBuffer());
  if (signal.aborted) return;
  const task = pdfjs.getDocument({
    data,
    cMapUrl: new URL("cmaps/", assets).href, cMapPacked: true,
    standardFontDataUrl: new URL("standard_fonts/", assets).href,
    wasmUrl: new URL("wasm/", assets).href,
    iccUrl: new URL("iccs/", assets).href,
    isEvalSupported: false,
  });
  let observer;
  signal.addEventListener("abort", () => {
    observer?.disconnect();
    void task.destroy().catch(() => {});
  }, {once: true});
  try {
    const pdf = await task.promise;
    if (signal.aborted) return;
    const sheets = Array.from({length: pdf.numPages}, (_, index) => {
      const sheet = document.createElement("div");
      sheet.className = "resume-sheet";
      sheet.dataset.page = String(index + 1);
      sheet.textContent = `Page ${index + 1}`;
      return sheet;
    });
    container.replaceChildren(...sheets);
    container.setAttribute("aria-label", `Original résumé · ${pdf.numPages} ${pdf.numPages === 1 ? "page" : "pages"}`);
    const nearby = new WeakSet();
    const pending = new WeakSet();
    observer = new IntersectionObserver((entries) => {
      for (const {target: sheet, isIntersecting} of entries) {
        if (!isIntersecting) {
          nearby.delete(sheet);
          if (sheet.firstElementChild) sheet.textContent = `Page ${sheet.dataset.page}`;
          continue;
        }
        nearby.add(sheet);
        if (sheet.firstElementChild || pending.has(sheet)) continue;
        pending.add(sheet);
        void drawPage(pdf, sheet, signal, nearby).finally(() => pending.delete(sheet));
      }
    }, {root: container, rootMargin: "220px 0px"});
    sheets.forEach((sheet) => observer.observe(sheet));
  } catch (error) {
    if (!signal.aborted) {
      await task.destroy().catch(() => {});
      throw error;
    }
  }
}

async function drawPage(pdf, sheet, signal, nearby) {
  try {
    const page = await pdf.getPage(Number(sheet.dataset.page));
    if (signal.aborted) return;
    const dimensions = page.getViewport({scale: 1});
    const size = Math.min(1500 / dimensions.width, 2100 / dimensions.height);
    const viewport = page.getViewport({scale: size});
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `Résumé page ${sheet.dataset.page}`);
    sheet.style.aspectRatio = `${dimensions.width} / ${dimensions.height}`;
    await page.render({canvas, viewport}).promise;
    if (!signal.aborted && nearby.has(sheet)) sheet.replaceChildren(canvas);
    page.cleanup();
  } catch {
    if (!signal.aborted) sheet.textContent = `Page ${sheet.dataset.page} could not be displayed. Open the original PDF to view it.`;
  }
}
