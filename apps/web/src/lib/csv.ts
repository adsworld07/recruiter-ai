/** Cells to a CSV file that Excel opens correctly. */

// A cell that starts like a formula is run by a spreadsheet; a candidate can type one into their own name.
// A phone number ("+91 98…") and a plain minus sign are left alone.
const FORMULA = /^(?:[=@\t\r]|[+-](?=[^\s\d(]|\d+\s*[-+*/(]))/;

const cell = (v: string) => `"${(FORMULA.test(v) ? `'${v}` : v).replace(/"/g, '""')}"`;

/** The mark at the start tells Excel the file is UTF-8, so £ and accents survive. */
export const toCsv = (rows: string[][]) => `\uFEFF${rows.map((r) => r.map(cell).join(",")).join("\r\n")}`;

/** "2026-12-23 15:12": sorts as it reads, and says its year. */
export function csvDate(at: string): string {
  const d = new Date(at);
  if (isNaN(d.getTime())) return "";
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
}
