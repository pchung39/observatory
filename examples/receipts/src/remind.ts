import OpenAI from "openai";

const openai = new OpenAI();

export async function draftReminder(name: string, missing: number): Promise<string> {
  const completion = await openai.chat.completions.create({
    model: "gpt-5-mini",
    messages: [
      { role: "system", content: "Write a short, friendly reminder to submit missing receipts." },
      { role: "user", content: `Name: ${name}. Missing receipts: ${missing}.` },
    ],
  });
  return completion.choices[0].message.content ?? "";
}
