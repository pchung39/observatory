import { db } from "./db";
import { extractReceipt } from "./extract";

export async function fileExpense(userId: string, receiptText: string) {
  const receipt = await extractReceipt(receiptText);
  if (receipt.amount === null) {
    await db.insert("needs_review", { userId, vendor: receipt.vendor });
    return { status: "needs_review" };
  }
  await db.insert("expenses", { userId, ...receipt });
  return { status: "filed", amount: receipt.amount };
}
