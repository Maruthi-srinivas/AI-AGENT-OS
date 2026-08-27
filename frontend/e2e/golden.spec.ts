import { expect, test } from "@playwright/test";

const password = "correct-horse";

const MINIMAL_PDF = `%PDF-1.1
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj
xref
0 4
0000000000 65535 f 
0000000009 00000 n 
0000000052 00000 n 
0000000101 00000 n 
trailer<</Size 4/Root 1 0 R>>
startxref
178
%%EOF
`;

test("golden path: register, agent, upload, chat, memory", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;

  await page.goto("/register");
  await page.getByTestId("register-email").fill(email);
  await page.getByTestId("register-password").fill(password);
  await page.getByTestId("register-submit").click();
  await expect(page).toHaveURL("/");

  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL("/login");
  await page.getByTestId("login-email").fill(email);
  await page.getByTestId("login-password").fill(password);
  await page.getByTestId("login-submit").click();
  await expect(page).toHaveURL("/");

  await page.goto("/agents");
  await page.getByTestId("agent-save").click();
  await expect(page.getByText("saved")).toBeVisible();

  await page.goto("/documents");
  await page.getByTestId("document-file").setInputFiles({
    name: "note.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(MINIMAL_PDF),
  });
  await page.getByTestId("document-upload").click();
  await expect(page.getByText("note.pdf")).toBeVisible();

  await page.goto("/");
  await page.getByTestId("chat-input").fill("Please call me Alex and prefer brief answers");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("chat-status")).toHaveText("done", { timeout: 60_000 });

  await page.goto("/memory");
  await expect(page.getByTestId("memory-list")).toContainText(/Alex|brief/i, { timeout: 20_000 });
});
