import type { ReactNode } from "react";
import type { Locale } from "./messages";
import { PHRASES_VI } from "./phrases-data";

export { PHRASES_VI };

const PATTERNS_VI: Array<[RegExp, (...args: string[]) => string]> = [
  [/^Last (\d+) days$/, (_, d) => `${d} ngày gần nhất`],
  [/^(\d+) tickets?$/, (_, n) => `${n} đơn`],
  [/^(\d+) of (\d+)$/, (_, a, b) => `${a} / ${b}`],
  [/^(\d+–\d+) of (\d+)$/, (_, range, total) => `${range} / ${total}`],
  [/^Step (\d+) of (\d+)$/, (_, a, b) => `Bước ${a} / ${b}`],
  [/^(\d+) steps?$/, (_, n) => `${n} bước`],
  [/^Under (\d+) days?$/, (_, n) => `Dưới ${n} ngày`],
  [/^Over (\d+) days?$/, (_, n) => `Trên ${n} ngày`],
  [/^(\d+)–(\d+) days$/, (_, a, b) => `${a}–${b} ngày`],
  [/^Late by (.+)$/, (_, dur) => `Trễ ${dur}`],
  [/^(.+) left, due soon$/, (_, dur) => `Còn ${dur}, sắp đến hạn`],
  [/^(.+) left$/, (_, dur) => `Còn ${dur}`],
  [/^No ticket is over (\d+) days old\.$/, (_, n) => `Không có đơn nào quá ${n} ngày.`],
  [
    /^Showing the newest (\d+) of (\d+)\. Search or filter to find the rest\.$/,
    (_, shown, total) => `Đang hiện ${shown} đơn mới nhất trong tổng số ${total}. Tìm kiếm hoặc lọc để xem thêm.`,
  ],
  [/^The (\d+) smallest are not shown\.$/, (_, n) => `Đã ẩn ${n} mục nhỏ nhất.`],
  [/^(\d+) late, (\d+) due soon, (\d+) not due yet$/, (_, a, b, c) => `${a} trễ hạn, ${b} sắp đến hạn, ${c} chưa đến hạn`],
  [
    /^(\d+) item\(s\) were left out because they looked like instructions\.$/,
    (_, n) => `Đã bỏ ${n} mục vì trông giống câu lệnh.`,
  ],
  [/^Messages are up to (.+) characters\.$/, (_, n) => `Tin nhắn dài tối đa ${n} ký tự.`],
  [/^Take ([A-Z]+-\d+-\d+)$/, (_, id) => `Nhận xử lý ${id}`],
  [/^Move ([A-Z]+-\d+-\d+)$/, (_, id) => `Chuyển đơn ${id}`],
  [/^Ticket ([A-Z]+-\d+-\d+)$/, (_, id) => `Đơn ${id}`],
  [/^Loading (.+?)(?:\.\.\.|…)?$/, (_, what) => `Đang tải ${what}…`],
  [/^Couldn't load (.+?)\.?$/, (_, what) => `Không thể tải ${what}.`],
];

export function translateText(text: string, locale: Locale): string {
  if (locale !== "vi") return text;
  const trimmed = text.trim();
  if (!trimmed) return text;
  const leading = text.slice(0, text.length - text.trimStart().length);
  const trailing = text.slice(text.trimEnd().length);

  const exact = PHRASES_VI[trimmed];
  if (exact !== undefined) return `${leading}${exact}${trailing}`;

  for (const [re, fn] of PATTERNS_VI) {
    const m = re.exec(trimmed);
    if (m) return `${leading}${fn(...m)}${trailing}`;
  }
  return text;
}

export function translateNode(node: ReactNode, locale: Locale): ReactNode {
  if (locale !== "vi" || node === null || node === undefined || typeof node === "boolean") {
    return node;
  }
  if (typeof node === "string") {
    return translateText(node, locale);
  }
  if (Array.isArray(node)) {
    return node.map((item) => (typeof item === "string" ? translateText(item, locale) : item));
  }
  return node;
}
