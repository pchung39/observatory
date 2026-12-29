/** The four kinds of test, in the order they are read. Other tags follow, as their own groups. */
const KINDS: Record<string, [string, string]> = {
  "common-path": ["Common path", "What your app sees most days"], "edge-case": ["Edge cases", "Unusual, but valid"],
  ambiguous: ["Ambiguous", "Unclear, or could mean two things"], adversarial: ["Adversarial", "Made to trick the model"],
};
export type Listed<T> = { t: T; i: number };

/** Tests sorted into groups by tag. A tag only one test has says nothing about a group, so those go last, together. */
export function grouped<T extends { tags: string[] }>(tests: T[]): { name: string; about: string; tests: Listed<T>[] }[] {
  const shared = (g: string) => tests.filter((t) => t.tags.includes(g)).length > 1;
  const kindOf = (t: T) => t.tags.find((g) => g in KINDS) ?? t.tags.find(shared) ?? "";
  const found = [...new Set(tests.map(kindOf))].filter((g) => g && !(g in KINDS));
  return [...Object.keys(KINDS), ...found, ""].map((g) => {
    const name = g.replace(/[-_]+/g, " ");
    const [label, about] = KINDS[g] ?? [name ? name[0].toUpperCase() + name.slice(1) : "Other", ""];
    return { name: label, about, tests: tests.map((t, i) => ({ t, i })).filter((x) => kindOf(x.t) === g) };
  }).filter((g) => g.tests.length > 0);
}
