import crypto from "crypto";
import { expect, test } from "@playwright/test";

const TEST_JWT_SECRET =
  process.env.DEV_AUTH_JWT_SECRET || "playwright-e2e-test-signing-key-32bytes";

function signHs256Jwt(userId: string, role = "msme_applicant"): string {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(
    JSON.stringify({
      sub: userId,
      app_metadata: { role },
      iat: Math.floor(Date.now() / 1000),
    }),
  ).toString("base64url");
  const signature = crypto
    .createHmac("sha256", TEST_JWT_SECRET)
    .update(`${header}.${payload}`)
    .digest("base64url");
  return `${header}.${payload}.${signature}`;
}

function buildMinimalPdfBuffer(lines: string[]): Buffer {
  // Minimal valid ASCII PDF 1.4 stream with explicit embedded text operators
  const escaped = lines
    .map((line, i) => `BT /F1 11 Tf 45 ${760 - i * 16} Td (${line.replace(/[()\\]/g, " ")}) Tj ET`)
    .join("\n");
  const stream = `${escaped}\n`;
  const objects = [
    "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
    "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
    "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
    "4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    `5 0 obj << /Length ${Buffer.byteLength(stream, "ascii")} >>\nstream\n${stream}endstream\nendobj\n`,
  ];
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  for (const obj of objects) {
    offsets.push(Buffer.byteLength(out, "ascii"));
    out += obj;
  }
  const xrefPos = Buffer.byteLength(out, "ascii");
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets) {
    out += `${String(off).padStart(10, "0")} 00000 n \n`;
  }
  out += `trailer << /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;
  return Buffer.from(out, "ascii");
}

test.describe("Phase 4 Knowledge Engine, Hybrid RAG & DocIntel E2E", () => {
  test("uploads binary PDF, detects speech-vs-doc contradiction, updates PathDelta & queries SourceVault", async ({
    page,
  }, testInfo) => {
    const token = signHs256Jwt(`p4-e2e-${testInfo.project.name}`);

    await page.goto("/workspace");
    await page.locator("#session-access > summary").click();
    await page.getByLabel("Bearer JWT token").fill(token);
    await page.getByRole("button", { name: "Authenticate session" }).click();
    await expect(page.getByLabel("Synthetic scenario fixture")).toBeVisible();

    // Load SCN-01 scenario starting in Micro Exempt filing (INR 38,00,000 turnover)
    await page.getByLabel("Synthetic scenario fixture").selectOption("SCN-01-NORMAL-PATHWAY");
    await page.getByRole("button", { name: "Load fixture" }).click();
    await expect(page.getByText("PATHWAY_MICRO_EXEMPT_FILING").first()).toBeVisible();

    // 1. Upload digital PDF showing higher audited turnover (75 lakh) -> triggers contradiction!
    await page.goto("/documents");
    await expect(page.getByTestId("doc-file-input")).toBeVisible();
    await expect(page.getByLabel("Evidence status")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Attach metadata reference" })).toHaveCount(0);
    const conflictPdf = buildMinimalPdfBuffer([
      "SYNTHETIC AUDITED TURNOVER LEDGER (DEV ONLY)",
      "Annual Turnover: INR 7500000.00",
      "Employee Count: 18",
    ]);
    await page.getByTestId("doc-file-input").setInputFiles({
      name: "synthetic_audit_75l.pdf",
      mimeType: "application/pdf",
      buffer: conflictPdf,
    });
    await page.getByTestId("upload-extract-btn").click();

    await expect(page.getByTestId("doc-discrepancy-alert")).toBeVisible();
    await expect(page.getByTestId("doc-discrepancy-alert")).toContainText("3800000");
    await expect(page.getByTestId("doc-discrepancy-alert")).toContainText("7500000");

    // 2. Confirm overriding earlier spoken value -> PathDelta flips to STANDARD pathway
    await page.getByLabel(/confirm replacing conflicting spoken values/i).check();
    await page.getByTestId("accept-extraction-btn").click();

    await expect(page.getByText("PATHWAY_STANDARD_REGISTRATION").first()).toBeVisible();

    // An uploaded declaration with a worker count but no sector remains incomplete.
    await page.getByLabel("Document category").selectOption("synthetic_identity_declaration");
    await page.getByTestId("doc-file-input").setInputFiles({
      name: "incomplete_identity.pdf",
      mimeType: "application/pdf",
      buffer: buildMinimalPdfBuffer(["Synthetic identity declaration", "Employee count: 18"]),
    });
    await page.getByTestId("upload-extract-btn").click();
    await expect(page.getByText(/Upload a replacement that includes enterprise sector/)).toBeVisible();
    await expect(page.getByTestId("accept-extraction-btn").last()).toBeDisabled();

    // 3. Verify readiness report shows invalidated initial pack cleanly
    await page.goto("/readiness");
    await expect(page.getByText(/invalidated/i).first()).toBeVisible();

    // 4. Inspect SourceVault and run RAG + CitationGuard query on /sources
    await page.goto("/sources");
    await page.getByTestId("rag-mode-select").selectOption("keyword_only");
    await page.getByTestId("rag-query-input").fill(
      "annual turnover threshold PATHWAY_MICRO_EXEMPT_FILING",
    );
    await page.getByTestId("rag-query-submit").click();

    await expect(page.getByTestId("rag-result-panel")).toBeVisible();
    await expect(page.getByTestId("rag-result-panel")).toContainText("SYN-CL-02");
    await expect(page.getByTestId("rag-result-panel")).toContainText("CitationGuard Verified");
  });
});
