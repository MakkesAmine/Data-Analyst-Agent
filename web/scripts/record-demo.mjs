// Films a two-minute demo of the running stack (docker compose up), with a visible pointer
// and short captions, and takes the README's screenshots.
//
//   node scripts/record-demo.mjs [http://localhost:3000]
//
// The questions are real: the API answers them with its model. Output: docs/demo/demo.webm
// and docs/images/*.png at the project's root.
import { chromium } from "@playwright/test";
import { mkdirSync, renameSync } from "node:fs";
import path from "node:path";

const BASE = process.argv[2] ?? "http://localhost:3000";
const ROOT = path.resolve(import.meta.dirname, "..", "..");
const VIDEO_DIR = path.join(ROOT, "docs", "demo");
const IMAGES = path.join(ROOT, "docs", "images");
mkdirSync(VIDEO_DIR, { recursive: true });
mkdirSync(IMAGES, { recursive: true });

const SIZE = { width: 1440, height: 900 };

function overlay() {
  window.addEventListener("DOMContentLoaded", () => {
    const pointer = document.createElement("div");
    pointer.id = "demo-pointer";
    Object.assign(pointer.style, {
      position: "fixed", left: "-40px", top: "-40px", width: "20px", height: "20px",
      borderRadius: "50%", background: "rgba(46, 61, 186, 0.35)", border: "2px solid #fff",
      boxShadow: "0 1px 6px rgba(24, 33, 43, 0.35)", transform: "translate(-50%, -50%)",
      pointerEvents: "none", zIndex: "99999",
    });
    document.body.appendChild(pointer);
    document.addEventListener("mousemove", (event) => {
      pointer.style.left = `${event.clientX}px`;
      pointer.style.top = `${event.clientY}px`;
    });
    const caption = document.createElement("div");
    caption.id = "demo-caption";
    Object.assign(caption.style, {
      position: "fixed", left: "50%", top: "18px", transform: "translateX(-50%)",
      padding: "10px 20px", borderRadius: "999px", background: "#18212B", color: "#F3F5F6",
      font: "600 16px 'Atkinson Hyperlegible Next Variable', system-ui, sans-serif",
      boxShadow: "0 10px 30px -10px rgba(24, 33, 43, 0.6)", opacity: "0",
      transition: "opacity 300ms", pointerEvents: "none", zIndex: "99999",
    });
    document.body.appendChild(caption);
  });
}

const pause = (page, ms) => page.waitForTimeout(ms);

async function caption(page, text) {
  await page.evaluate((value) => {
    const element = document.getElementById("demo-caption");
    if (!element) return;
    element.textContent = value;
    element.style.opacity = value ? "1" : "0";
  }, text);
}

// The README's screenshots show the interface only: the caption steps aside for them.
async function shot(page, name) {
  const text = await page.evaluate(() => document.getElementById("demo-caption")?.textContent ?? "");
  await caption(page, "");
  await page.evaluate(() => {
    const pointer = document.getElementById("demo-pointer");
    if (pointer) pointer.style.visibility = "hidden";
  });
  await pause(page, 400);
  await page.screenshot({ path: path.join(IMAGES, name) });
  await page.evaluate(() => {
    const pointer = document.getElementById("demo-pointer");
    if (pointer) pointer.style.visibility = "visible";
  });
  await caption(page, text);
}

async function pointAt(page, locator) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 18 });
}

async function click(page, locator) {
  await pointAt(page, locator);
  await pause(page, 250);
  await locator.click();
}

async function answered(page) {
  await page.waitForFunction(() => !document.querySelector('article[aria-busy="true"]'), null, {
    timeout: 180_000,
  });
}

async function ask(page, question) {
  const box = page.getByRole("textbox");
  await click(page, box);
  await box.pressSequentially(question, { delay: 32 });
  await pause(page, 400);
  await click(page, page.getByRole("button", { name: "Ask" }));
}

function figure(page, value) {
  return page.locator("article").last().locator("button", { hasText: value }).first();
}

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: SIZE,
  recordVideo: { dir: VIDEO_DIR, size: SIZE },
  colorScheme: "light",
});
await context.addInitScript(overlay);
const page = await context.newPage();
const started = Date.now();

// 1. The home page.
await page.goto(BASE);
await page.getByRole("heading", { name: "Ask the Olist database" }).waitFor();
await pause(page, 800);
await shot(page, "home.png");
await caption(page, "Ask the Olist store's data, in English or French");
await pause(page, 2500);
await pointAt(page, page.getByRole("button", { name: /Which 5 states/ }).first());
await pause(page, 2500);

// 2. A starter question, the six stages, the checked answer.
await caption(page, "A starter question goes into the box");
await click(page, page.getByRole("button", { name: "Which 10 product categories bring in the most revenue?" }).first());
await pause(page, 900);
await click(page, page.getByRole("button", { name: "Ask" }));
await caption(page, "The agent works through six stages, live");
await pause(page, 1800);
await shot(page, "working.png");
await answered(page);
await caption(page, "Every highlighted figure was checked against the result");
await pause(page, 5500);

// 3. Figures linked to their bar, then to their cell.
await caption(page, "Point at a figure: its bar stands out");
for (const value of ["1258681.34", "1036988.68", "911954.32"]) {
  if (await figure(page, value).count()) {
    await pointAt(page, figure(page, value));
    await pause(page, 2200);
  }
}
await shot(page, "answer.png");
const linked = page.locator("article").last().locator("p button").nth(1);
await caption(page, "Select it: the table shows the cell it comes from");
await click(page, linked);
await pause(page, 4500);
await shot(page, "table.png");
await caption(page, "The read-only SQL the agent wrote and checked");
await click(page, page.locator("article").last().getByRole("tab", { name: "SQL" }));
await pause(page, 4500);

// 4. A follow-up question.
const followUp = page.locator("article").last().getByRole("button", { name: /share of the total|top 10/ });
if (await followUp.count()) {
  await caption(page, "Suggested follow-ups keep the conversation going");
  await click(page, followUp.first());
  await pause(page, 700);
  await click(page, page.getByRole("button", { name: "Ask" }));
  await answered(page);
  await pause(page, 5500);
}

// 5. An ambiguous question in French: the agent asks which meaning.
await caption(page, "An ambiguous question, in French: the agent asks which meaning");
await ask(page, "Quels sont les meilleurs États ?");
await answered(page);
const choices = page
  .locator("article")
  .last()
  .locator('section[aria-label="The agent asks which meaning you want"] button');
if (await choices.count()) {
  await pause(page, 1500);
  await shot(page, "clarification.png");
  await click(page, choices.first());
  await answered(page);
}
await pause(page, 5500);

// 6. An off-topic question is refused.
await caption(page, "Off-topic questions are refused, in one call");
await ask(page, "What will the weather be in Tunis tomorrow?");
await answered(page);
await pause(page, 4000);

// 7. The tables, searchable; a column goes into the question.
await caption(page, "Search the tables; a column name goes into the question");
const search = page.getByPlaceholder("Find a table or a column");
await click(page, search);
await search.pressSequentially("review", { delay: 60 });
await pause(page, 1200);
const column = page.getByRole("button", { name: /review_score/ }).first();
if (await column.count()) await click(page, column);
await pause(page, 3000);

// 8. A new conversation, and an example answered in advance: it opens at once.
await caption(page, "Examples answered in advance open at once, with no model call");
await click(page, page.getByRole("button", { name: "New conversation" }));
await pause(page, 1500);
await click(page, page.getByRole("button", { name: /Combien de commandes ont été passées chaque mois/ }).last());
await pause(page, 6000);

await caption(page, "Data Analyst Agent: LangGraph, MCP, PostgreSQL, FastAPI, Next.js");
await pause(page, 4500);

const video = page.video();
await context.close();
const target = path.join(VIDEO_DIR, "demo.webm");
renameSync(await video.path(), target);

// 9. The phone screenshot, from an example answered in advance (no model call).
const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
const mobile = await phone.newPage();
await mobile.goto(BASE);
const example = mobile.getByRole("button", { name: /How many orders came from each/ });
if (await example.count()) {
  await example.click();
  await mobile.waitForTimeout(2500);
  await mobile.locator("article").last().scrollIntoViewIfNeeded();
}
await mobile.screenshot({ path: path.join(IMAGES, "phone.png") });
await phone.close();
await browser.close();
console.log(`demo recorded in ${Math.round((Date.now() - started) / 1000)} s: ${target}`);
