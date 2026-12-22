// Runs axe (WCAG 2.2 AA) on sign-in, studio and Settings of a synthetic demo instance: phone and
// desktop, light and dark, Dutch and English. Demo mode has no stored keys or model lists. PYTHON names the interpreter, CHROME the browser.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const axe = createRequire(import.meta.url).resolve("axe-core/axe.min.js");
const base = "http://localhost:8799";
const server = spawn(process.env.PYTHON || "python", [fileURLToPath(new URL("serve.py", import.meta.url))],
  { stdio: ["ignore", "pipe", "inherit"] });
let failures = 0;

async function scan(page, name) {
  await page.addScriptTag({ path: axe });
  const { violations, incomplete } = await page.evaluate(() => axe.run(document, {
    runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
  }));
  for (const v of incomplete) console.log(`${name}: check by hand: ${v.id} (${v.nodes.length})`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  if (wide) violations.push({ id: "page-scrolls-sideways", help: "Content is wider than the screen", nodes: [] });
  for (const v of violations) {
    failures++;
    console.log(`${name}: ${v.id}: ${v.help}`);
    for (const n of v.nodes) console.log(`   ${n.target.join(" ")}`);
  }
  if (!violations.length) console.log(`${name}: ok`);
}

try {
  const lines = createInterface({ input: server.stdout });
  const owner = JSON.parse((await lines[Symbol.asyncIterator]().next()).value);
  for (let i = 0; !(await fetch(base + "/health").then((r) => r.ok, () => false)); i++) {
    if (i > 50) throw Error("The demo instance did not start");
    await new Promise((r) => setTimeout(r, 200));
  }
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
  // The page's own content policy would refuse the injected checker.
  const signIn = await browser.newContext({ bypassCSP: true, locale: "en-GB", viewport: { width: 390, height: 844 } });
  const page = await signIn.newPage();
  await page.goto(base);
  await page.waitForSelector("#primary:visible");
  await scan(page, "sign-in");
  await page.fill("#username", "owner");
  await page.fill("#pass", owner.password);
  await page.click("#submit-password");
  await page.waitForSelector("#second:visible");
  await scan(page, "second step");
  await page.fill("#otp", owner.code);
  await page.click("#verify-code");
  await page.waitForSelector("#room:visible");
  const storageState = await signIn.storageState();
  for (const [size, viewport] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1280, height: 900 }]])
    for (const colorScheme of ["light", "dark"])
      for (const locale of ["nl-NL", "en-GB"]) {
        const context = await browser.newContext({ bypassCSP: true, storageState, viewport, colorScheme, locale });
        const tab = await context.newPage();
        const name = `${size} ${colorScheme} ${locale.slice(0, 2)}`;
        await tab.goto(base);
        await tab.waitForSelector("#room:visible");
        await scan(tab, `studio ${name}`);
        await tab.goto(base + "/settings.html");
        await tab.waitForSelector("details.service");
        await scan(tab, `settings ${name}`);
        for (const [i, card] of (await tab.locator("details.service").all()).entries()) {
          await card.locator("summary").click();
          await scan(tab, `settings card ${i + 1} ${name}`);
        }
        await context.close();
      }
  await browser.close();
} finally {
  server.kill();
}
console.log(failures ? `${failures} problems` : "No problems");
process.exit(failures ? 1 : 0);
