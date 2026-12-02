// The step-by-step guides to IT Help, in Vietnamese and English.

import { AGENT_USE, DEPARTMENT_READ, INFRA_READ_OWN } from "./session";
import { DEMO_IDS } from "./tour-mock";
import type { Tour, Words } from "@/components/tour/types";

const w = (vi: string, en: string): Words => ({ vi, en });

const TICKET_PAGE = "^/tickets/[^/]+$";

/** The guide that opens by itself the first time someone signs in. */
export const FIRST_TOUR = "start";

export const TOURS: Tour[] = [
  {
    id: "start",
    title: w("Làm quen với IT Help", "Getting started"),
    summary: w(
      "IT Help làm gì, trò chuyện với trợ lý ở đâu, lịch sử hội thoại, yêu cầu của bạn và hồ sơ.",
      "What IT Help does, where to chat with the assistant, conversation history, your tickets and profile.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Chào mừng đến IT Help", "Welcome to IT Help"),
        href: "/",
        body: w(
          "Gặp sự cố máy tính, tài khoản, phần mềm hay tài nguyên Cloud? Hỏi trực tiếp trợ lý AI tại đây bằng lời của bạn.\n\nTrợ lý tra cứu các trang trợ giúp đã được IT cấp quyền (và kiểm tra tài nguyên Cloud trong phạm vi quyền của bạn nếu có). Khi cần nhân viên IT hỗ trợ, trợ lý soạn sẵn bản nháp phiếu để bạn kiểm tra trước khi gửi.",
          "Trouble with a computer, account, app or cloud resource? Ask the AI assistant here in your own words.\n\nIt searches manager-approved help pages (and checks cloud resources you own if applicable). When IT staff need to step in, it drafts a ticket for you to review before submitting.",
        ),
      },
      {
        title: w("Gõ câu hỏi", "Type your question"),
        target: "#composer",
        side: "top",
        when: (u) => !!u.permissions?.includes(AGENT_USE),
        body: w(
          "Mô tả vấn đề: bạn đã thử gì, chuyện gì xảy ra, thông báo lỗi (hoặc tên/ID máy chủ, ổ đĩa Cloud nếu liên quan). Nhấn Enter để gửi, Shift+Enter để xuống dòng.",
          "Describe the problem: what you tried, what happened, any error message (plus server, volume or network names/IDs if it's about Cloud). Enter sends; Shift+Enter starts a new line.",
        ),
      },
      {
        title: w("Câu hỏi thường gặp", "Common requests"),
        target: "main section ul, section ul",
        when: (u) => !!u.permissions?.includes(AGENT_USE),
        body: w(
          "Bấm một gợi ý để hỏi ngay mà không cần gõ.",
          "Click a starter prompt to ask it straight away without typing.",
        ),
      },
      {
        title: w("Cuộc trò chuyện mới & lịch sử", "New chat & history"),
        target: "aside button",
        text: "New chat",
        expandSidebar: true,
        side: "right",
        when: (u) => !!u.permissions?.includes(AGENT_USE),
        body: w(
          "Bấm \"New chat\" để bắt đầu cuộc trò chuyện mới. Các cuộc trò chuyện trước vẫn được lưu ngay bên dưới trong thanh bên — bạn có thể mở lại bất cứ lúc nào hoặc xoá bớt khi không cần.",
          "Press \"New chat\" to start a fresh thread. Earlier conversations stay saved right below in the sidebar so you can reopen or delete them anytime.",
        ),
      },
      {
        title: w("Đơn của tôi", "My tickets"),
        target: 'aside a[href="/tickets"]',
        expandSidebar: true,
        side: "right",
        body: w(
          "Theo dõi mọi yêu cầu đã gửi cho đội IT: xem trạng thái, trả lời thêm thông tin, đánh giá sau khi xử lý xong hoặc mở lại nếu lỗi quay lại.",
          "Follow every ticket handed off to IT: check status, reply with more details, rate resolved help, or reopen if the issue returns.",
        ),
      },
      {
        title: w("Phiếu của phòng ban", "Department tickets"),
        target: 'aside a[href="/department"]',
        expandSidebar: true,
        side: "right",
        when: (u) => !!u.permissions?.includes(DEPARTMENT_READ),
        body: w(
          "Dành cho trưởng phòng: xem danh sách (đã che dữ liệu cá nhân) các yêu cầu IT do thành viên trong phòng ban bạn phụ trách và các đơn vị trực thuộc gửi.",
          "For department heads: view masked tickets raised by people in the departments you head and all sub-departments underneath.",
        ),
      },
      {
        title: w("Thông báo", "Notifications"),
        target: 'aside button[aria-label^="Notifications"]',
        expandSidebar: true,
        side: "right",
        body: w(
          "Chuông báo khi IT trả lời, khi yêu cầu được giải quyết, hoặc khi có cập nhật về một sự cố diện rộng ảnh hưởng đến bạn. Bấm để đọc và mở thẳng phiếu liên quan.",
          "The bell notifies you when IT replies, when a ticket is resolved, or when a mass-incident update affects you. Click any item to jump straight to it.",
        ),
      },
      {
        title: w("Hồ sơ của bạn", "Your profile"),
        target: 'aside a[href="/profile"]',
        expandSidebar: true,
        side: "right",
        body: w(
          "Bấm tên tài khoản ở cuối thanh bên để xem phòng ban, quản lý trực tiếp và cài đặt thông báo của bạn.",
          "Click your username at the bottom of the sidebar to view your department, line manager and notification settings.",
        ),
      },
      {
        title: w("Hướng dẫn luôn ở đây", "Guides are always here"),
        target: '[data-tour="guides-link"]',
        expandSidebar: true,
        side: "right",
        body: w(
          "Mở Hướng dẫn bất cứ lúc nào để xem lại. Tiếp theo nên xem \"Hỏi và nhận câu trả lời\".",
          "Open Guides any time to replay one. \"Ask and get an answer\" is a good next one.",
        ),
      },
    ],
  },

  {
    id: "ask",
    title: w("Hỏi và nhận câu trả lời", "Ask and get an answer"),
    summary: w(
      "Cách trò chuyện với trợ lý AI: che dữ liệu cá nhân, theo dõi quá trình tra cứu, xác nhận thao tác Cloud, bản nháp phiếu trước khi gửi và lịch sử hội thoại.",
      "How the AI assistant works: personal data masking, live check trace, cloud confirmations, editable ticket handoff drafts and saved history.",
    ),
    audience: (u) => !!u.permissions?.includes(AGENT_USE),
    steps: [
      {
        title: w("Hỏi cụ thể", "Ask specifically"),
        href: "/",
        target: "#composer",
        side: "top",
        body: w(
          "Gõ câu hỏi và nhấn Enter. Viết càng cụ thể càng tốt: tên ứng dụng, thông báo lỗi, bạn đã thử gì. Nếu bạn hỏi về hạ tầng Cloud, hãy ghi rõ tên hoặc ID máy chủ, ổ đĩa hay mạng.",
          "Type your question and press Enter. Be specific: the app name, exact error message, and what you tried. If you're asking about Cloud, include the server, volume or network name or ID.",
        ),
      },
      {
        title: w("Dữ liệu cá nhân được che tự động", "Personal data is masked automatically"),
        body: w(
          "Trước khi tin nhắn được xử lý, email, số điện thoại, thông tin nhạy cảm hay khoá bí mật được thay bằng các ô như [EMAIL_1]. Chỉ nhân viên được phân quyền mới có thể xem giá trị thật trên phiếu, và mọi lần xem đều ghi nhật ký kiểm toán.",
          "Before your message is processed, emails, phone numbers and sensitive details are replaced with chips like [EMAIL_1]. Only authorised staff can reveal real values on a ticket, and every reveal is audited.",
        ),
      },
      {
        title: w("Quá trình tra cứu & câu trả lời kèm nguồn", "Live check trace & cited answers"),
        body: w(
          "Trong khi trả lời, bạn có thể mở mục quá trình kiểm tra (trace) để xem trợ lý đã tra cứu trang trợ giúp nào hoặc tài nguyên nào. Mọi câu trả lời từ kho tri thức đều chỉ dựa trên các trang đã được quản lý IT cấp quyền và đính kèm nguồn tham chiếu.",
          "You can expand the assistant's trace to see exactly which approved help pages or resources it checked. Knowledge-base answers come strictly from manager-authorised pages with cited sources.",
        ),
      },
      {
        title: w("Tài nguyên Cloud & thẻ xác nhận", "Cloud checks, choices & confirmations"),
        when: (u) => !!u.permissions?.includes(INFRA_READ_OWN),
        body: w(
          "Khi kiểm tra tài nguyên Cloud trong phạm vi của bạn, nếu có nhiều tài nguyên trùng tên, trợ lý hiện thẻ chọn nhanh để bạn chỉ đúng mục cần xem.\n\nTrợ lý luôn chạy dưới đúng quyền của bạn và KHÔNG BAO GIỜ tự thay đổi hạ tầng: mọi thao tác đề xuất đều hiện thẻ xác nhận để bạn kiểm tra rồi mới bấm xác nhận.",
          "When inspecting your cloud resources, if several match, the assistant shows interactive choice cards so you can pick the exact one.\n\nIt always acts strictly as you and NEVER modifies cloud resources on its own: every proposed change presents a confirmation card that only runs when you confirm.",
        ),
      },
      {
        title: w("Bàn giao cho IT bằng bản nháp phiếu", "Hand off with an editable ticket draft"),
        body: w(
          "Khi cần nhân viên IT xử lý (hoặc khi bạn đề nghị chuyển cho người), trợ lý sẽ soạn sẵn một bản nháp phiếu gồm tiêu đề, mô tả đã tóm tắt và danh mục ngay trong khung chat.\n\nBạn kiểm tra, chỉnh sửa nếu muốn rồi bấm \"Open ticket\" — không có phiếu nào được gửi đi khi bạn chưa xác nhận. Sau khi mở, liên kết tới phiếu hiện ngay trong cuộc trò chuyện.",
          "When IT staff need to help (or you ask to talk to a person), the assistant prepares an editable ticket draft with subject, summary and category right in the thread.\n\nReview or edit it, then press \"Open ticket\" — nothing is submitted until you confirm. A direct link to the new ticket appears right in the chat.",
        ),
      },
      {
        title: w("Lịch sử hội thoại được lưu lại", "Saved conversation history"),
        target: "aside button",
        text: "New chat",
        expandSidebar: true,
        side: "right",
        body: w(
          "Mọi cuộc trò chuyện được lưu trong thanh bên để bạn quay lại tiếp tục hoặc tra cứu bất cứ lúc nào. Bấm \"New chat\" khi muốn mở chủ đề mới mà không làm mất lịch sử cũ.",
          "Your conversations stay saved in the sidebar so you can revisit or continue them anytime. Press \"New chat\" for a new topic without losing previous threads.",
        ),
      },
    ],
  },

  {
    id: "tickets",
    title: w("Theo dõi yêu cầu", "Follow your requests"),
    summary: w(
      "Xem trạng thái, trả lời IT, đánh giá, và mở lại khi vấn đề chưa được giải quyết.",
      "See the status, reply to IT, rate the help, and reopen when it isn't fixed.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Đơn của tôi", "My tickets"),
        href: "/tickets",
        target: "main h1",
        body: w(
          "\"Đang mở\" là các yêu cầu IT còn đang xử lý; \"30 ngày qua\" là các yêu cầu đã xong gần đây. Bấm một yêu cầu để mở.",
          "\"Open\" lists requests IT is still working on; \"Last 30 days\" the ones finished recently. Click one to open it.",
        ),
      },
      {
        title: w("Trạng thái", "Status"),
        target: "main header",
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.openTicket}`,
        mockPhase: "open",
        wait: w(
          "Mở một yêu cầu mẫu trong danh sách, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open a sample request from the list, or press \"Open sample\" to go on.",
        ),
        body: w(
          "Trạng thái, nhóm đang xử lý, ngày mở và hạn giải quyết. Khi IT chờ bạn trả lời, hoặc khi đang có sự cố diện rộng, hạn tạm dừng.",
          "The status, the team on it, when it opened and when it's due. While IT waits for you, or during an outage, the deadline pauses.",
        ),
      },
      {
        title: w("Trao đổi", "The thread"),
        target: "main ol",
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.openTicket}`,
        mockPhase: "open",
        side: "top",
        body: w(
          "Mọi trao đổi giữa bạn và IT, theo thời gian.",
          "Everything said between you and IT, in order.",
        ),
      },
      {
        title: w("Trả lời", "Reply"),
        target: '[aria-label="Reply"]',
        closest: "form",
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.openTicket}`,
        mockPhase: "open",
        body: w(
          "IT hỏi thêm thông tin? Trả lời ở đây. Trả lời của bạn cũng được che dữ liệu cá nhân, và yêu cầu quay lại với IT.",
          "IT asked for more? Reply here. Your reply is masked for personal data too, and the request goes back to IT.",
        ),
      },
      {
        title: w("Đánh giá", "Rate the help"),
        target: '[aria-label="Rating"]',
        closest: "section",
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.openTicket}`,
        mockPhase: "resolved",
        body: w(
          "Khi yêu cầu đã được giải quyết, chấm từ 1 đến 5 và góp ý nếu muốn. Đánh giá giúp IT biết điều gì cần làm tốt hơn.",
          "Once a request is resolved, rate it 1 to 5, with a comment if you like. It tells IT what to do better.",
        ),
      },
      {
        title: w("Chưa giải quyết được?", "Still not fixed?"),
        target: "main h2",
        text: "Still not fixed",
        closest: "section",
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.openTicket}`,
        mockPhase: "resolved",
        body: w(
          "Trong 7 ngày sau khi giải quyết, mô tả điều vẫn chưa ổn và mở lại yêu cầu: nó quay lại với IT. Sau 7 ngày, một yêu cầu mới liên kết với yêu cầu cũ được tạo.",
          "Within 7 days of it being resolved, say what still doesn't work and reopen it: it goes back to IT. After 7 days, a new request linked to the old one is created instead.",
        ),
      },
    ],
  },

  {
    id: "department",
    title: w("Phiếu của phòng ban", "Department tickets"),
    summary: w(
      "Theo dõi các yêu cầu IT do thành viên trong phòng ban bạn phụ trách và các đơn vị trực thuộc gửi.",
      "Keep track of IT tickets raised by people in the departments you head and sub-departments beneath them.",
    ),
    audience: (u) => !!u.permissions?.includes(DEPARTMENT_READ),
    steps: [
      {
        title: w("Tổng quan phòng ban", "Department overview"),
        href: "/department",
        target: "main header",
        body: w(
          "Trưởng phòng thấy toàn bộ yêu cầu của phòng ban mình và các phòng ban con trực thuộc tại đây. Trang chỉ để theo dõi — đội IT xử lý các phiếu này và dữ liệu cá nhân luôn được che.",
          "Department heads see tickets from their department and every sub-department beneath it here. This view is read-only — support works the tickets, and personal data stays masked.",
        ),
      },
      {
        title: w("Lọc Đang mở / Tất cả", "Filter Open / All"),
        href: "/department",
        target: "main header button",
        text: "Open",
        body: w(
          "Chuyển nhanh giữa \"Open\" (chỉ phiếu đang xử lý) và \"All\" (bao gồm cả phiếu đã giải quyết).",
          "Switch between \"Open\" (active tickets only) and \"All\" (including resolved tickets).",
        ),
      },
      {
        title: w("Danh sách phiếu", "Ticket list"),
        href: "/department",
        target: "main .divide-y",
        side: "top",
        body: w(
          "Mỗi dòng hiển thị tiêu đề đã che, mã phiếu, người gửi, đơn vị trực thuộc, ngày tạo, trạng thái hiện tại và nhóm IT đang phụ trách.",
          "Each row shows the masked subject, ticket ID, requester, department, date, current status and assigned IT team.",
        ),
      },
    ],
  },
];
