# Receipts: a second example app for Observatory

A small TypeScript expense app. `extractReceipt` reads receipt text with Claude and returns the
vendor, amount and currency, validated with zod. `fileExpense` saves it, or sends it to review
when the amount is missing. `draftReminder` writes a reminder email with an OpenAI model.

It is a fixture: Observatory's skill and discovery are tested on a clean copy of it, without
any `.observatory/` files. It is never installed or run.
