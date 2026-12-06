import { expect, test, type Page } from "@playwright/test";

const STATES = "Which 5 states have the most customers?";

async function ask(page: Page, question: string) {
  await page.getByRole("textbox").fill(question);
  await page.getByRole("textbox").press("Enter");
}

// The explanation is cut by its figures, each a button with a hidden description: look for
// the figure itself rather than for one run of text.
function figure(page: Page, value: string) {
  return page.locator("button", { hasText: value }).first();
}

test("a starter question goes into the box, then gets an answer with its chart", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Ask the Olist database" })).toBeVisible();
  await page.getByRole("button", { name: STATES }).click();
  await expect(page.getByRole("textbox")).toHaveValue(STATES);
  await page.getByRole("button", { name: "Ask" }).click();

  await expect(page.getByRole("heading", { name: STATES })).toBeVisible();
  await expect(figure(page, "40302")).toBeVisible();
  await expect(figure(page, "40302")).toHaveAccessibleName("40302, from row 1, column customers");
  await expect(page.getByRole("tab", { name: "Chart" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("figure svg")).toBeVisible();
  await expect(page.getByText("6 model calls")).toBeVisible();
});

test("a figure of the explanation leads to its cell in the table", async ({ page }) => {
  await page.goto("/");
  await ask(page, STATES);
  await figure(page, "12384").click();
  await expect(page.getByRole("tab", { name: "Table" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("td[data-lit]")).toHaveText("12,384");
});

test("the tabs move with the arrow keys", async ({ page }) => {
  await page.goto("/");
  await ask(page, STATES);
  await page.getByRole("tab", { name: "Chart" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Table" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "SQL" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("COUNT(DISTINCT customer_unique_id)")).toBeVisible();
});

test("a follow-up question goes into the box", async ({ page }) => {
  await page.goto("/");
  await ask(page, STATES);
  await page.getByRole("button", { name: "What share of the total is each one?" }).click();
  await expect(page.getByRole("textbox")).toHaveValue("What share of the total is each one?");
  await expect(page.getByRole("textbox")).toBeFocused();
});

test("an ambiguous question asks for a choice, then answers", async ({ page }) => {
  await page.goto("/");
  await ask(page, "Which are the best states?");
  await page.getByRole("button", { name: "By number of customers" }).click();
  await expect(page.getByText("You chose")).toContainText("By number of customers");
  await expect(figure(page, "40302")).toBeVisible();
});

test("an off-topic question is refused politely", async ({ page }) => {
  await page.goto("/");
  await ask(page, "What is the weather in Tunis?");
  await expect(page.getByText("I can't answer this question with these data.")).toBeVisible();
});

test("a refused request shows the API's message and a way to retry", async ({ page }) => {
  await page.goto("/");
  await ask(page, "busy question");
  // Next.js has its own alert region (the route announcer): pick ours by its text.
  await expect(page.getByRole("alert").filter({ hasText: "A question is still running" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask again" })).toBeVisible();
});

test("on a phone, nothing is wider than the screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await ask(page, STATES);
  await expect(figure(page, "40302")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
