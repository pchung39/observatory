export const db = {
  async insert(table: string, row: Record<string, unknown>): Promise<void> {
    // Stands in for the real database client.
    void table;
    void row;
  },
};
