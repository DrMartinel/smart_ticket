import type { ReactNode } from "react";
import type { Locale } from "./messages";
import { PHRASES_VI } from "./phrases-data";

export { PHRASES_VI };

const PATTERNS_VI: Array<[RegExp, (...args: string[]) => string]> = [
  [/^Fixes (\d+), breaks (\d+)$/, (_, a, b) => `Sửa đúng ${a}, làm sai ${b}`],
  [
    /^Made-up tickets checked: (\d+) passed, (\d+) fixed, (\d+) replaced\.$/,
    (_, a, b, c) => `Đã kiểm tra đơn tự tạo: ${a} đạt, ${b} đã sửa, ${c} đã thay.`,
  ],
  [/^Open (.+) settings$/, (_, n) => `Mở cài đặt ${n}`],
  [/^Review drift detected — started auto-fix eval runs for: (.+)\.$/, (_, t) => `Phát hiện độ lệch, đã chạy đánh giá tự sửa cho: ${t}.`],
  [/^Tags recently checked \(24h cooldown or in-flight\): (.+)\.$/, (_, t) => `Thẻ vừa được kiểm tra hoặc đang chạy: ${t}.`],
  [/^and (\d+) more$/, (_, n) => `và ${n} đơn nữa`],
  [
    /^Too few test tickets: (\d+) of (\d+) with this tag, (\d+) of (\d+) with other tags\.$/,
    (_, a, b, c, d) => `Quá ít đơn để thử: ${a} / ${b} đơn có thẻ này, ${c} / ${d} đơn có thẻ khác.`,
  ],
  [/^Last (\d+) days$/, (_, d) => `${d} ngày gần nhất`],
  [/^(\d+) tickets?$/, (_, n) => `${n} đơn`],
  [/^(\d+) of (\d+)$/, (_, a, b) => `${a} / ${b}`],
  [/^(\d+–\d+) of (\d+)$/, (_, range, total) => `${range} / ${total}`],
  [/^(\d+) runs$/, (_, n) => `${n} lần chạy`],
  [/^(\d+) worked$/, (_, n) => `${n} thành công`],
  [/^(\d+) failed$/, (_, n) => `${n} lỗi`],
  [/^(\d+) (min|h|d) ago$/, (_, n, unit) => `${n} ${{ min: "phút", h: "giờ", d: "ngày" }[unit as "min" | "h" | "d"]} trước`],
  [/^(\d+) days$/, (_, n) => `${n} ngày`],
  [/^(\d+) more than the (\d+) days before$/, (_, n, d) => `Nhiều hơn ${n} so với ${d} ngày trước đó`],
  [/^(\d+) fewer than the (\d+) days before$/, (_, n, d) => `Ít hơn ${n} so với ${d} ngày trước đó`],
  [/^Same as the (\d+) days before$/, (_, d) => `Bằng ${d} ngày trước đó`],
  [/^(\d+) of (\d+) tickets$/, (_, a, b) => `${a} / ${b} đơn`],
  [/^(\d+) of (\d+) matches$/, (_, a, b) => `${a} / ${b} lần khớp`],
  [/^(\d+) fix(?:es)? didn't work\. A person has to look\.$/, (_, n) => `${n} lần sửa không thành công. Cần có người xem.`],
  [/^"(.+)" is ready to run by itself\.$/, (_, t) => `"${t}" đã sẵn sàng tự chạy.`],
  [/^Runbooks failed more often than they worked in the last (\d+) days\.$/, (_, d) => `Trong ${d} ngày gần nhất, sổ tay lỗi nhiều hơn thành công.`],
  [
    /^Staff still make most fixes by hand\. "(.+)" could take over (\d+)\.$/,
    (_, t, n) => `Phần lớn việc sửa vẫn do nhân viên tự làm. "${t}" có thể làm thay ${n} lần.`,
  ],
  [/^No runbook ran in the last (\d+) days\.$/, (_, d) => `Không có sổ tay nào chạy trong ${d} ngày gần nhất.`],
  [/^(\d+) checks pass$/, (_, n) => `Qua ${n} bước kiểm tra`],
  [/^See the (\d+) checks$/, (_, n) => `Xem ${n} bước kiểm tra`],
  [/^Step (\d+) of (\d+)$/, (_, a, b) => `Bước ${a} / ${b}`],
  [/^(\d+) steps?$/, (_, n) => `${n} bước`],
  [/^Under (\d+) days?$/, (_, n) => `Dưới ${n} ngày`],
  [/^Over (\d+) days?$/, (_, n) => `Trên ${n} ngày`],
  [/^(\d+)–(\d+) days$/, (_, a, b) => `${a}–${b} ngày`],
  [/^Version (\d+)$/, (_, n) => `Phiên bản ${n}`],
  [/^Condition (\d+)$/, (_, n) => `Điều kiện ${n}`],
  [/^Condition (\d+): the limit is not a number$/, (_, n) => `Điều kiện ${n}: giới hạn không phải là số`],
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
    /^Wrong starts on past tickets: (\d+) before, (\d+) after$/,
    (_, a, b) => `Số lần bật sai trên đơn cũ: trước ${a}, sau ${b}`,
  ],
  [
    /^(\d+) tickets? needs? you$/,
    (_, n) => `${n} đơn cần bạn xử lý`,
  ],
  [/^Its suggestion became version (\d+)$/, (_, n) => `Gợi ý đã thành phiên bản ${n}`],
  [/^The last suggestion became version (\d+)$/, (_, n) => `Gợi ý gần nhất đã thành phiên bản ${n}`],
  [/^Drafting a plan, attempt (\d+) of (\d+)$/, (_, a, b) => `Đang soạn kế hoạch, lần ${a} / ${b}`],
  [/^Learned from (\d+) tickets$/, (_, n) => `Học từ ${n} đơn`],
  [/^Looking for better conditions, attempt (\d+) of (\d+)$/, (_, a, b) => `Đang tìm điều kiện tốt hơn, lần ${a} / ${b}`],
  [/^One added condition avoids (\d+) mistakes?$/, (_, n) => `Thêm một điều kiện tránh được ${n} lần làm sai`],
  [/^The suggestion avoids (\d+) mistakes?$/, (_, n) => `Gợi ý tránh được ${n} lần làm sai`],
  [/^Your conditions would make (\d+) mistakes?$/, (_, n) => `Điều kiện của bạn lẽ ra làm sai ${n} lần`],
  [/^Turn (.+ v\d+) live\?$/, (_, n) => `Bật chạy thật ${n}?`],
  [/^Discard (.+ v\d+)\?$/, (_, n) => `Bỏ ${n}?`],
  [/^Stop (.+ v\d+)\?$/, (_, n) => `Dừng ${n}?`],
  [/^Take over (.+ v\d+)\?$/, (_, n) => `Tiếp quản ${n}?`],
  [/^It can't start anything: (.+) no longer has access$/, (_, who) => `Kế hoạch không chạy được: ${who} không còn quyền`],
  [/^(\d+) tickets matched$/, (_, n) => `Khớp ${n} đơn`],
  [
    /^In the (?:(\d+) )?(minute|hour|day)s? before the ticket\.$/,
    (_, n, unit) => `Trong ${n ?? 1} ${{ minute: "phút", hour: "giờ", day: "ngày" }[unit] ?? unit} trước khi có đơn.`,
  ],
  [/^And (\d+) safety checks that always apply$/, (_, n) => `Và ${n} kiểm tra an toàn luôn áp dụng`],
  [/^New version (\d+)$/, (_, n) => `Phiên bản mới ${n}`],
  [/^From version (\d+)$/, (_, n) => `Từ phiên bản ${n}`],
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
