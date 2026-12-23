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
  [/^Version (\d+)$/, (_, n) => `Phiên bản ${n}`],
  [/^Condition (\d+)$/, (_, n) => `Điều kiện ${n}`],
  [/^Remove condition (\d+)$/, (_, n) => `Bỏ điều kiện ${n}`],
  [/^Attempt (\d+)$/, (_, n) => `Lần thử ${n}`],
  [/^(\d+) lines$/, (_, n) => `${n} dòng`],
  [/^(\d+) servers?$/, (_, n) => `${n} máy chủ`],
  [/^Acts in (.+)'s name$/, (_, who) => `Chạy dưới tên ${who}`],
  [
    /^(\d+) right, (\d+) wrong, (\d+) missed$/,
    (_, a, b, c) => `${a} đúng, ${b} sai, ${c} bỏ sót`,
  ],
  [
    /^Wrong starts on the test tickets: (\d+) before, (\d+) after$/,
    (_, a, b) => `Số lần bật sai trên đơn thử: trước ${a}, sau ${b}`,
  ],
  [
    /^(\d+) tickets? needs? you$/,
    (_, n) => `${n} đơn cần bạn xử lý`,
  ],
  [
    /^Suggested version (\d+), saved as a draft\. Nothing runs until you test it\.$/,
    (_, n) => `Đã đề xuất phiên bản ${n}, lưu ở dạng nháp. Chưa có gì chạy cho tới khi bạn thử nó.`,
  ],
  [/^Test (.+ v\d+)\?$/, (_, n) => `Thử ${n}?`],
  [/^Turn (.+ v\d+) live\?$/, (_, n) => `Bật chạy thật ${n}?`],
  [/^Discard (.+ v\d+)\?$/, (_, n) => `Bỏ ${n}?`],
  [/^Stop (.+ v\d+)\?$/, (_, n) => `Dừng ${n}?`],
  [/^Change (.+ server)$/, (_, n) => `Đổi ${n}`],
  [/^Take over (.+ v\d+)\?$/, (_, n) => `Tiếp quản ${n}?`],
  [/^It can't start anything: (.+) no longer has access$/, (_, who) => `Kế hoạch không chạy được: ${who} không còn quyền`],
  [/^New version (\d+)$/, (_, n) => `Phiên bản mới ${n}`],
  [/^From version (\d+)$/, (_, n) => `Từ phiên bản ${n}`],
  [
    /^(?:(\d+) days?)?(?: and )?(?:(\d+) matching tickets?)? to go$/,
    (_, days, tickets) =>
      `Còn ${[days && `${days} ngày`, tickets && `${tickets} đơn khớp`].filter(Boolean).join(" và ")}`,
  ],
  [/^condition (\d+) changes the answer on fewer than (\d+) tickets: remove it$/i, (_, i, n) => `Điều kiện ${i} chỉ ảnh hưởng dưới ${n} đơn: hãy bỏ nó`],
  [/^it was right on (\d+) tickets; at least (\d+) are needed$/i, (_, a, b) => `Đúng ở ${a} đơn; cần ít nhất ${b}`],
  [/^(\d+) of its (\d+) starts were wrong; at least (\d+%) must be right$/i, (_, a, b, c) => `${a} / ${b} lần bật bị sai; cần đúng ít nhất ${c}`],
  [
    /^only (\d+) past tickets show when not to start; at least (\d+) are needed$/i,
    (_, a, b) => `Chỉ ${a} đơn cũ cho thấy khi nào không nên bật; cần ít nhất ${b}`,
  ],
  [/^it would have been wrong on (\d+) older tickets: (.+)$/i, (_, n, ids) => `Lẽ ra đã làm sai ở ${n} đơn cũ: ${ids}`],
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
