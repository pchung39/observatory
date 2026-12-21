import { z } from "zod";

export const Receipt = z.object({
  vendor: z.string(),
  amount: z.number().nullable(),
  currency: z.string().length(3),
});

export type Receipt = z.infer<typeof Receipt>;
