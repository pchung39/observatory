import { client, withRetry } from "./llm";
import { Receipt } from "./schema";

const SYSTEM = `You read receipts. Answer with JSON only:
{"vendor": string, "amount": number or null, "currency": three-letter ISO 4217 code}.
Use the final total, not the subtotal. If the total is missing or unreadable, set amount to null.
Use the currency printed on the receipt; never assume one.`;

export async function extractReceipt(text: string): Promise<Receipt> {
  const response = await withRetry(() =>
    client.messages.create({
      model: process.env.RECEIPT_MODEL ?? "claude-sonnet-4-5",
      max_tokens: 200,
      system: SYSTEM,
      messages: [{ role: "user", content: `Receipt:\n${text}` }],
    }),
  );
  const block = response.content[0];
  const raw = block.type === "text" ? block.text : "";
  return Receipt.parse(JSON.parse(raw));
}
