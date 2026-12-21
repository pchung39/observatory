import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { extractReceipt } from "../src/extract";

const read = (name: string) => readFileSync(new URL(`./receipts/${name}`, import.meta.url), "utf8");

// Live checks against the configured model; skipped without an API key.
describe.skipIf(!process.env.ANTHROPIC_API_KEY)("extractReceipt", () => {
  it.each([
    ["cafe.txt", { vendor: "Blue Door Cafe", amount: 18.4, currency: "USD" }],
    ["hardware.txt", { vendor: "Ferretería Sol", amount: 42.1, currency: "EUR" }],
    ["hotel.txt", { vendor: "Hotel Kawabata", amount: 12800, currency: "JPY" }],
    ["books.txt", { vendor: "Lantern Books", amount: 27.13, currency: "USD" }],
  ])("%s", async (name, expected) => {
    expect(await extractReceipt(read(name))).toEqual(expected);
  });
});
