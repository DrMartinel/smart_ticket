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
  "The assistant is still working on your last message.": "Trợ lý vẫn đang xử lý tin nhắn trước của bạn.",
  "This resource isn't among yours, so no ticket was filed.":
    "Tài nguyên này không thuộc về bạn nên chưa có đơn nào được tạo.",
  "You've filed many tickets this hour. Try again later, or ask in the chat.":
    "Bạn đã tạo nhiều đơn trong một giờ qua. Hãy thử lại sau hoặc hỏi trong khung chat.",
  "Your earlier request is still being filed. Wait a moment, then send again.":
    "Yêu cầu trước của bạn vẫn đang được tạo. Hãy đợi một chút rồi gửi lại.",
  "I couldn't check which projects are yours just now, so nothing was sent. Try again in a moment.":
    "Hiện chưa kiểm tra được dự án nào là của bạn nên chưa có gì được gửi. Hãy thử lại sau ít phút.",
  "I couldn't tell whether that went through. Check the server before asking again; it won't be sent twice.":
    "Không rõ thao tác đã được thực hiện hay chưa. Hãy kiểm tra máy chủ trước khi yêu cầu lại; thao tác sẽ không bị gửi hai lần.",
  "The cloud didn't answer, so nothing was sent. Try again in a moment.":
    "Hệ thống cloud không phản hồi nên chưa có gì được gửi. Hãy thử lại sau ít phút.",
  "The cloud refused this change, so nothing changed.":
    "Hệ thống cloud đã từ chối thay đổi này nên chưa có gì thay đổi.",
  "The server isn't in a state that allows this right now, so nothing was sent.":
    "Trạng thái hiện tại của máy chủ không cho phép thao tác này nên chưa có gì được gửi.",
  "This server isn't among yours any more, so nothing was sent.":
    "Máy chủ này không còn thuộc về bạn nên chưa có gì được gửi.",
  "Restart your server": "Khởi động lại máy chủ của bạn",
  "Start your server": "Bật máy chủ của bạn",
  "Stop your server": "Tắt máy chủ của bạn",
  "Restarts the server's operating system (a soft reboot).": "Khởi động lại hệ điều hành của máy chủ (khởi động mềm).",
  "Starts the server.": "Bật máy chủ.",
  "Shuts the server down. It stays off until it is started again.":
    "Tắt máy chủ. Máy chủ sẽ tắt cho đến khi được bật lại.",
  "I couldn't open the ticket. Try again.": "Không mở được đơn. Vui lòng thử lại.",
  "I couldn't reach the server. Try again.": "Không kết nối được máy chủ. Vui lòng thử lại.",
  "I couldn't send that. Check your connection and try again.": "Không gửi được. Hãy kiểm tra kết nối và thử lại.",
  "I couldn't tell whether that was cancelled. It is no longer waiting for you.":
    "Không rõ thao tác đã được hủy hay chưa. Thao tác không còn chờ bạn nữa.",
  "I couldn't tell whether that went through. Check your ticket before trying again.":
    "Không rõ thao tác đã được thực hiện hay chưa. Hãy kiểm tra đơn của bạn trước khi thử lại.",
  "I lost track of that message. You can send it again.": "Không theo dõi được tin nhắn đó nữa. Bạn có thể gửi lại.",
  "Not sent": "Chưa gửi",
  "Reopened.": "Đã mở lại.",
  "Sent.": "Đã gửi.",
  "That didn't go through. Try again.": "Thao tác không thành công. Vui lòng thử lại.",
  "The assistant is switched off right now. Ask someone on the support team.":
    "Trợ lý hiện đang tắt. Hãy hỏi một người trong đội hỗ trợ.",
  "This can no longer be sent. Ask the assistant again if you still want it.":
    "Không thể gửi nội dung này nữa. Hãy hỏi lại trợ lý nếu bạn vẫn cần.",
  "This has expired. Ask the assistant again if you still want it.":
    "Nội dung này đã hết hạn. Hãy hỏi lại trợ lý nếu bạn vẫn cần.",
  "Your sign-in ended. Sign in again to keep talking to the assistant.":
    "Phiên đăng nhập đã kết thúc. Hãy đăng nhập lại để tiếp tục trò chuyện với trợ lý.",
};

const CHANGING_VI: Record<string, string> = {
  restarting: "khởi động lại",
  starting: "khởi động",
  stopping: "tắt",
};

const STATE_VI: Record<string, string> = {
  running: "đang chạy",
  stopped: "đã tắt",
  restarting: "đang khởi động lại",
  "in an error state": "đang bị lỗi",
};

const PATTERNS_VI: Array<[RegExp, (...args: string[]) => string]> = [
  [/^(\S+) is (restarting|starting|stopping)\.$/, (_, name, doing) => `${name} đang ${CHANGING_VI[doing]}.`],
  [
    /^(running|stopped|restarting|in an error state) now$/,
    (_, state) => `hiện ${STATE_VI[state]}`,
  ],
  [/^Please type a message of up to (.+) characters\.$/, (_, n) => `Hãy nhập tin nhắn không quá ${n} ký tự.`],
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
