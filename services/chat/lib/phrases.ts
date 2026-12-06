import type { ReactNode } from "react";
import type { Locale } from "./messages";

export const PHRASES_VI: Record<string, string> = {
  "AI proposal": "Đề xuất AI",
  "Ask IT a question. Answers come from approved knowledge-base pages; anything else goes to a person.":
    "Đặt câu hỏi cho bộ phận IT. Câu trả lời đến từ các trang hướng dẫn được phê duyệt; mọi vấn đề khác sẽ được chuyển cho nhân viên hỗ trợ.",
  "Assistant steps": "Các bước của trợ lý",
  "Back": "Quay lại",
  "Cancel": "Hủy",
  "Cancelled": "Đã hủy",
  "Close": "Đóng",
  "Confirm": "Xác nhận",
  "Dismiss": "Bỏ qua",
  "Done": "Hoàn tất",
  "English": "Tiếng Anh",
  "I couldn't load this server's details just now.": "Không thể tải chi tiết máy chủ này lúc này.",
  "IT Help": "Hỗ trợ IT",
  "Next": "Tiếp theo",
  "Not sure": "Chưa chắc chắn",
  "Nothing was sent.": "Chưa có gì được gửi.",
  "Promise": "Cam kết",
  "Skip guide": "Bỏ qua hướng dẫn",
  "That ticket was closed too long ago to reopen, so a new one was opened:":
    "Đơn này đã đóng quá lâu nên không thể mở lại; hệ thống đã tạo một đơn mới:",
  "Tiếng Việt": "Tiếng Việt",
  "What the assistant looked at": "Những gì trợ lý đã xem",
  "request": "yêu cầu",
};

const PATTERNS_VI: Array<[RegExp, (...args: string[]) => string]> = [
  [/^Step (\d+) of (\d+)$/, (_, a, b) => `Bước ${a} / ${b}`],
  [/^(\d+) steps?$/, (_, n) => `${n} bước`],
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
