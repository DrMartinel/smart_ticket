// The step-by-step guides to each feature of the support console, in Vietnamese and English.

import { adminGroups } from "./areas";
import { P, can, canEverywhere } from "./permissions";
import { DEMO_IDS } from "./tour-mock";
import type { CurrentUser } from "./auth";
import type { Tour, Words } from "@/components/tour/types";

const w = (vi: string, en: string): Words => ({ vi, en });

const HEADER = "main header";
const H1 = "main h1";
const TABLE = 'main [data-slot="table-container"]';
const TICKET_PAGE = "^/tickets/[^/]+$";
const OPEN_A_TICKET = w(
  "Mở một phiếu mẫu trong bảng (bấm vào tiêu đề), hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
  "Open a sample ticket in the table (click its subject), or press \"Open sample\" to go on.",
);

const has = (urn: string) => (u: CurrentUser) => can(u, urn);
const isReviewer = (u: CurrentUser) => can(u, P.reviewQueue) && can(u, P.ticketsAllCategories);
const hasTeam = (u: CurrentUser) => (u.teams ?? []).length > 0;
const hasAdmin = (u: CurrentUser) => adminGroups(u).length > 0;

/** The guide that opens by itself the first time someone signs in. */
export const FIRST_TOUR = "start";

export const TOURS: Tour[] = [
  {
    id: "start",
    title: w("Làm quen với bảng điều khiển", "Getting started"),
    summary: w(
      "Bảng điều khiển gồm những gì, mỗi phần ở đâu, và nên bắt đầu từ đâu.",
      "What the console holds, where each part lives, and where to begin.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Chào mừng đến Smart Ticket", "Welcome to Smart Ticket"),
        href: "/tickets?view=review",
        body: w(
          "Đây là nơi cán bộ IT xử lý phiếu hỗ trợ. Ở cổng Chat, trợ lý AI (Assistant) trả lời người dùng từ các trang trợ giúp đã được cấp quyền, kiểm tra tài nguyên Cloud, và soạn sẵn phiếu khi cần bàn giao.\n\nKhi phiếu vào hệ thống, bộ phân loại (Triage) chấm điểm và rẽ theo 4 nhánh cố định: tự chuyển nhóm (auto_route), chờ người duyệt (hitl), chặn bảo mật (block), hoặc leo thang (escalate). AI chỉ đề xuất; con người và quy tắc mới quyết định.",
          "This is where IT staff handle support tickets. In Chat, the AI Assistant answers from authorised help pages, inspects cloud resources, and drafts a ticket on handoff.\n\nOnce a ticket arrives, Triage scores it and follows 4 deterministic branches: auto-route to the owning team (auto_route), human review (hitl), security block (block), or escalate. The AI only proposes; people and rules decide.",
        ),
      },
      {
        title: w("Hai khu vực", "Two areas"),
        target: '[data-tour="area-switch"]',
        side: "right",
        when: hasAdmin,
        body: w(
          "Workspace là nơi làm việc hằng ngày: phiếu, nhóm, trang trợ giúp, tài nguyên Cloud và bảo mật. Admin là nơi theo dõi và quản trị hệ thống: số liệu, quyền KB, cờ triển khai, ngưỡng và cài đặt. Bấm để chuyển qua lại.",
          "Workspace is for daily work: tickets, teams, help pages, cloud resources and security. Admin is for watching and running the system: insights, KB authority, rollout, thresholds and settings. Click to switch between them.",
        ),
      },
      {
        title: w("Phiếu", "Tickets"),
        target: '[data-tour="nav-tickets"]',
        side: "right",
        body: w(
          "Các danh sách phiếu bạn làm hằng ngày:\n• Needs review: phiếu đang chờ người duyệt. Con số màu vàng là số phiếu đang chờ.\n• Assigned to me: phiếu đang giao cho bạn.\n• Open / Resolved / All tickets: mọi phiếu theo trạng thái.\nBên dưới là Board (bảng kéo thả), SLA at risk (phiếu sắp trễ hạn) và Sự cố (sự cố diện rộng).",
          "The ticket lists you work from every day:\n• Needs review: tickets waiting for a reviewer. The amber number is how many.\n• Assigned to me: tickets you own.\n• Open / Resolved / All tickets: every ticket by state.\nBelow are Board (drag and drop), SLA at risk (tickets close to their deadline) and Incidents (mass outages).",
        ),
      },
      {
        title: w("Thông báo", "Notifications"),
        target: 'aside button[aria-label^="Notifications"]',
        side: "right",
        body: w(
          "Chuông báo khi có việc cho bạn: phiếu được giao, phiếu sắp trễ hạn, bản nháp chờ duyệt, cảnh báo bảo mật. Bấm vào để xem và mở thẳng mục liên quan.",
          "The bell tells you when something needs you: a ticket assigned, a deadline close, a draft to review, a security alert. Click it to read them and jump to the item.",
        ),
      },
      {
        title: w("Nhóm của bạn", "Your teams"),
        target: '[data-tour="nav-teams"]',
        side: "right",
        when: (u) => hasTeam(u) || can(u, P.teamsManage),
        body: w(
          "Hàng chờ của nhóm bạn: phiếu thuộc nhóm nhưng chưa ai nhận. Bạn nhận phiếu ở đây, và xem khối lượng việc của từng người.",
          "Your team's queue: tickets the team owns that nobody has taken. Take tickets from here and see each member's workload.",
        ),
      },
      {
        title: w("Trang trợ giúp", "Help pages"),
        target: '[data-tour="nav-knowledge"]',
        side: "right",
        body: w(
          "Kho trang trợ giúp mà trợ lý AI (Chat Assistant) trích dẫn khi trả lời người dùng. Chỉ trang được quản lý cấp quyền mới được trợ lý dùng để trả lời tự động. Biên tập viên viết và sửa trang qua bản nháp có người thứ hai duyệt.",
          "The help pages the Chat Assistant cites when answering users. Only pages a manager has authorised can be used for automatic answers. Editors write and change pages through drafts a second person approves.",
        ),
      },
      {
        title: w("Tài nguyên Cloud", "Cloud resources"),
        target: '[data-tour="nav-cloud"]',
        side: "right",
        when: has(P.infraRead),
        body: w(
          "Xem máy chủ, ổ đĩa (volumes), mạng, cảnh báo đang kích hoạt và số liệu Prometheus trong các dự án bạn có quyền truy cập. Có hướng dẫn riêng \"Tài nguyên Cloud\".",
          "Browse servers, volumes, networks, firing alerts and Prometheus metrics across the projects you can reach. See the dedicated \"Cloud resources\" guide.",
        ),
      },
      {
        title: w("Trợ lý bảng điều khiển", "Console Assistant"),
        target: 'button[aria-label="Open the assistant"]',
        side: "left",
        when: (u) => can(u, P.agentUse) && can(u, P.ticketsRead),
        body: w(
          "Nút Assistant nằm ở góc dưới bên phải mọi trang Workspace. Trợ lý chạy với đúng quyền của bạn: tra cứu phiếu, trang trợ giúp, tài nguyên Cloud và soạn sẵn đề xuất hoặc thẻ xác nhận — không bao giờ tự ghi thay đổi khi bạn chưa bấm xác nhận.",
          "The Assistant button sits at the bottom-right of every Workspace page. It reads tickets, help pages and cloud resources as you and prepares review drafts or confirmation cards — it never writes anything without your explicit OK.",
        ),
      },
      {
        title: w("Bảo mật", "Security"),
        target: '[data-tour="nav-security"]',
        side: "right",
        when: has(P.securityQueue),
        body: w(
          "Cảnh báo bảo mật và nhật ký xem dữ liệu cá nhân. Báo cáo bảo mật và nút tắt tự động hoá (Rollout) nằm trong Admin.",
          "Security alerts and the personal-data access log. The security report and the automation off switch (Rollout) are in Admin.",
        ),
      },
      {
        title: w("Admin: số liệu", "Admin: insights"),
        href: "/admin",
        target: '[data-tour="nav-insights"]',
        side: "right",
        when: hasAdmin,
        body: w(
          "Đây là khu vực Admin. Dashboard cho biết chất lượng phân loại và vận hành; Báo cáo cho số liệu SLA, nhóm, người duyệt, KB, CSAT, triển khai, bảo mật, sự cố và thông báo tuỳ quyền của bạn.",
          "This is the Admin area. Dashboard shows triage quality and operations; Reports covers SLA, teams, reviewers, KB, CSAT, rollout, security, incidents and notifications according to your permissions.",
        ),
      },
      {
        title: w("Admin: quản trị", "Admin: governance"),
        target: '[data-tour="nav-governance"]',
        side: "right",
        when: hasAdmin,
        body: w(
          "Kiểm soát phạm vi tự động hoá: quyền trả lời tự động của từng trang trợ giúp và nhật ký của nó, cờ triển khai tự chuyển nhóm (Rollout), và tệp ngưỡng đang chạy.",
          "Controls what may act on its own: each help page's automatic-answer authority and log, the auto-routing rollout flag, and the loaded thresholds.",
        ),
      },
      {
        title: w("Admin: cài đặt", "Admin: settings"),
        target: '[data-tour="nav-settings"]',
        side: "right",
        when: (u) => can(u, P.teamsManage) || can(u, P.workflowsManage) || can(u, P.categoriesRead) || can(u, P.peopleRead),
        body: w(
          "Danh mục phiếu, Khách hàng (hạng ưu tiên Cloud), Quy trình, SLA, Nhân sự & phân quyền (Nhân sự, Phòng ban, Nhóm, Vai trò, Rà soát quyền), Thông báo và Runbook. Mọi thay đổi đều ghi lý do vào nhật ký kiểm toán.",
          "Categories, Customers (cloud priority tiers), Workflows, SLA, People & access (People, Departments, Teams, Roles, Access reviews), Notifications and Runbooks. Every change requires a reason and is logged.",
        ),
      },
      {
        title: w("Tài khoản của bạn", "Your account"),
        href: "/tickets?view=review",
        target: '[data-tour="account"]',
        side: "right",
        body: w(
          "• My notifications: chọn ngôn ngữ và kênh nhận thông báo.\n• My availability: báo nghỉ để tạm dừng giao phiếu mới.\n• My access: xem toàn bộ quyền hiện tại của bạn và nguồn cấp.\n• My access reviews: giữ lại hoặc thu hồi quyền đang chờ bạn rà soát.",
          "• My notifications: choose your language and channels.\n• My availability: mark yourself away so new tickets skip you.\n• My access: inspect every permission you hold and where it comes from.\n• My access reviews: keep or revoke grants awaiting your review.",
        ),
      },
      {
        title: w("Hướng dẫn luôn ở đây", "Guides are always here"),
        target: '[data-tour="guides-link"]',
        side: "right",
        body: w(
          "Mỗi tính năng có một hướng dẫn từng bước như thế này. Mở Hướng dẫn bất cứ lúc nào để xem lại hoặc học tính năng mới. Nên bắt đầu với \"Duyệt phiếu\".",
          "Every feature has a step-by-step guide like this one. Open Guides any time to replay one or learn a new feature. \"Review a ticket\" is a good next one.",
        ),
      },
    ],
  },

  {
    id: "review",
    title: w("Duyệt phiếu", "Review a ticket"),
    summary: w(
      "Từ hàng chờ duyệt đến quyết định: đọc phiếu, xem phân tích AI & tóm tắt trợ lý, nhận phiếu, trả lời ba câu hỏi và lưu.",
      "From the review queue to a decision: read the ticket, inspect triage & assistant context, claim it, answer three questions and save.",
    ),
    audience: isReviewer,
    steps: [
      {
        title: w("Hàng chờ duyệt", "The review queue"),
        href: "/tickets?view=review",
        target: H1,
        body: w(
          "Mọi phiếu bộ phân loại không đủ chắc để tự chuyển nhóm (auto_route) đều đến đây: độ tin cậy thấp, có dữ liệu cá nhân chưa che hết, có runbook cần phê duyệt, hoặc đang chạy shadow. Phiếu ưu tiên cao và chờ lâu nhất nằm trên cùng.",
          "Every ticket triage isn't sure enough to auto-route comes here: low confidence, unmasked personal data, a runbook needing approval, or shadow mode. High priority and longest waiting come first.",
        ),
      },
      {
        title: w("Tìm phiếu", "Find a ticket"),
        target: '[aria-label^="Search tickets"]',
        body: w(
          "Gõ mã phiếu (TKT-…) hoặc vài chữ trong tiêu đề rồi bấm Search.",
          "Type a ticket id (TKT-…) or words from the subject and press Search.",
        ),
      },
      {
        title: w("Danh sách", "The list"),
        target: TABLE,
        side: "top",
        body: w(
          "Mỗi dòng cho biết độ ưu tiên, hàng chờ (lý do phiếu cần người), trạng thái, SLA và thời gian. Bấm tiêu đề để mở phiếu.",
          "Each row shows the priority, the queue (why it needs a person), the status, its SLA and age. Click the subject to open it.",
        ),
      },
      {
        title: w("Yêu cầu", "The request"),
        target: '[data-tour="ticket-request"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "pending",
        wait: OPEN_A_TICKET,
        side: "right",
        body: w(
          "Nội dung người gửi viết, đã che dữ liệu cá nhân. Các ô như [EMAIL_1] là chỗ dữ liệu bị che. Nếu bạn đã nhận phiếu, bấm vào ô để xem giá trị thật: bạn phải ghi lý do và mỗi lần xem đều được ghi nhật ký.",
          "What the requester wrote, with personal data masked. Chips like [EMAIL_1] stand for masked values. Once you've claimed the ticket, click one to see the real value: you give a reason, and every reveal is logged.",
        ),
      },
      {
        title: w("AI kết luận gì", "What the AI concluded"),
        target: '[data-tour="ticket-what-the-ai-concluded"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "pending",
        side: "right",
        body: w(
          "Dòng đầu là quyết định phân loại (auto_route, hitl, block hoặc escalate) và lý do. \"Shadow mode\" nghĩa là hệ thống chỉ ghi lại điều nó sẽ làm, còn người vẫn duyệt.\n\nNếu phiếu được bàn giao từ Chat Assistant, mục này còn hiện tóm tắt của trợ lý, các nguồn trợ lý đã kiểm tra và cuộc trò chuyện trước đó. Bên dưới là danh mục, độ chắc chắn, điểm tin cậy và \"Show the scoring details\".",
          "The first line is the routing decision (auto_route, hitl, block, or escalate) and why. \"Shadow mode\" means the system only records what it would have done while a person still decides.\n\nFor tickets handed off from Chat, you also see the Assistant's summary, what it checked, and the conversation that led here — plus category, confidence, trust score and \"Show the scoring details\".",
        ),
      },
      {
        title: w("Nhận phiếu để duyệt", "Claim the review"),
        target: '[data-tour="ticket-review"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "pending",
        side: "right",
        body: w(
          "Bấm \"Claim it\" để nhận việc duyệt; người khác sẽ thấy bạn đang làm. Phiếu không có mục Review nghĩa là không cần duyệt.",
          "Press \"Claim it\" to take the review; others will see it's yours. A ticket with no Review section doesn't need one.",
        ),
      },
      {
        title: w("Ba câu hỏi & bản nháp trợ lý", "Three questions & assistant drafts"),
        target: '[data-tour="ticket-review"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "claimed",
        side: "right",
        body: w(
          "1. Danh mục AI chọn có đúng không? Nếu No, chọn danh mục đúng.\n2. Nên làm gì?\n   • Approve: đồng ý để phiếu đi đúng như phân loại đề xuất.\n   • Reroute: chuyển sang nhóm khác.\n   • Escalate: đẩy lên cấp xử lý cao hơn.\n   • Reject: từ chối đề xuất để xử lý thủ công.\n3. Vì sao? Bắt buộc cho mọi lựa chọn khác Approve — ghi điều AI làm sai hoặc thiếu.\n\nNếu Trợ lý bảng điều khiển đã soạn nháp quyết định, bạn kiểm tra, chỉnh sửa rồi áp dụng ngay tại đây.",
          "1. Is the AI's category right? If No, pick the right category.\n2. What should happen?\n   • Approve: go ahead with what triage proposed.\n   • Reroute: send it to another team.\n   • Escalate: hand to someone more senior.\n   • Reject: decline the proposal and handle manually.\n3. Why? Required for anything other than Approve — note what triage missed.\n\nIf the Console Assistant prepared a review draft, inspect, edit or apply it right here.",
        ),
      },
      {
        title: w("Lưu quyết định", "Save the decision"),
        target: '[data-tour="ticket-review"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "claimed",
        side: "right",
        body: w(
          "Lưu xong, quyết định của bạn được thực hiện ngay: phiếu vào đúng nhóm phụ trách, leo thang hoặc chờ xử lý thủ công. Mọi quyết định đều ghi nhật ký kiểm toán và trở thành ví dụ huấn luyện cho mô hình phân loại.",
          "Once saved, your decision runs immediately: the ticket routes to the right team, escalates, or stays manual. Every decision is logged for audit and becomes a training example for triage.",
        ),
      },
      {
        title: w("Lịch sử", "History"),
        target: '[data-tour="ticket-history"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.reviewTicket}`,
        mockPhase: "claimed",
        side: "right",
        body: w(
          "Mọi việc đã xảy ra với phiếu, theo thời gian: AI chạy, quyết định, chuyển trạng thái, đổi người phụ trách.",
          "Everything that happened to the ticket, in order: AI runs, decisions, status moves, changes of owner.",
        ),
      },
    ],
  },

  {
    id: "work",
    title: w("Xử lý phiếu được giao", "Work an assigned ticket"),
    summary: w(
      "Nhận phiếu, trả lời người gửi, chuyển trạng thái, đổi độ ưu tiên, giao lại, chạy runbook và báo nghỉ.",
      "Take a ticket, reply to the requester, move its status, change priority, reassign, run a runbook and book leave.",
    ),
    audience: isReviewer,
    steps: [
      {
        title: w("Phiếu của bạn", "Your tickets"),
        href: "/tickets?view=mine",
        target: H1,
        body: w(
          "Sau khi duyệt hoặc chuyển nhóm, phiếu được giao cho một người trong nhóm phụ trách. Phiếu đang giao cho bạn nằm ở đây.",
          "After review or routing, a ticket is assigned to someone in the owning team. The ones assigned to you are here.",
        ),
      },
      {
        title: w("Người phụ trách", "Owner"),
        target: '[data-tour="ticket-owner"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        wait: OPEN_A_TICKET,
        side: "left",
        body: w(
          "Ai đang giữ phiếu và thuộc nhóm nào. Nếu phiếu chưa có người, bấm Take để nhận. \"Reassign…\" giao cho người hoặc nhóm khác, kèm lý do.",
          "Who has the ticket and which team. If nobody does, press Take. \"Reassign…\" hands it to another person or team, with a reason.",
        ),
      },
      {
        title: w("Trả lời và ghi chú", "Reply and note"),
        target: '[data-tour="ticket-comments"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        side: "right",
        body: w(
          "• Public reply: người gửi đọc được. Trả lời công khai đầu tiên dừng đồng hồ phản hồi của SLA.\n• Internal note: chỉ nhân viên thấy.\nCần thêm thông tin? Tích \"Also move to Waiting on requester\": phiếu chờ người gửi và đồng hồ SLA tạm dừng.\n\nMọi bình luận đều được che dữ liệu cá nhân trước khi lưu.",
          "• Public reply: the requester reads it. The first public reply meets the SLA response clock.\n• Internal note: staff only.\nNeed more information? Tick \"Also move to Waiting on requester\": the ticket waits and its SLA clock pauses.\n\nEvery comment is masked for personal data before it's saved.",
        ),
      },
      {
        title: w("Chuyển trạng thái", "Move the status"),
        target: '[data-tour="ticket-status"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        side: "left",
        body: w(
          "\"Move to\" chỉ hiện những bước quy trình cho phép từ trạng thái hiện tại. Số \"checks\" là các điều kiện phải thoả trước khi chuyển (ví dụ phải có ghi chú giải quyết). Khi phiếu đang ở giai đoạn phân loại, chưa chuyển được.",
          "\"Move to\" lists only the moves the workflow allows from here. \"checks\" are conditions the move must meet (a resolution note, say). While triage still has the ticket, it can't be moved.",
        ),
      },
      {
        title: w("Độ ưu tiên, khách hàng và SLA", "Priority, customer & SLA"),
        target: '[data-tour="ticket-details"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        side: "left",
        body: w(
          "\"Change…\" bên cạnh Priority đổi độ ưu tiên kèm lý do; hạn SLA được tính lại theo chính sách mới. Nếu người gửi thuộc một khách hàng Cloud, hạng khách hàng (standard / business / enterprise) hiện ngay ở đây và nâng sàn ưu tiên ban đầu của phiếu.",
          "\"Change…\" beside Priority changes it with a reason; the SLA deadline recalculates from the new policy. If the requester belongs to a cloud customer, their tier (standard / business / enterprise) appears here and raises the ticket's starting priority floor.",
        ),
      },
      {
        title: w("Trường tuỳ chỉnh của quy trình", "Workflow custom fields"),
        target: '[data-tour="ticket-fields"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        side: "left",
        body: w(
          "Các trường do quy trình định nghĩa (như Root cause, Resolution summary, Needs vendor escalation). Một số trường bắt buộc phải điền trước khi chuyển trạng thái, hoặc tự kích hoạt hành động khi bạn đổi giá trị.",
          "Fields defined by the ticket's workflow (such as Root cause, Resolution summary, Needs vendor escalation). Some gate status moves via checks, or fire automatic actions when changed.",
        ),
      },
      {
        title: w("Tín hiệu Cloud (Cues)", "Cloud cues"),
        target: '[data-tour="ticket-cues"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        when: has(P.infraRead),
        side: "right",
        body: w(
          "Nếu phiếu nhắc đến máy chủ, ổ đĩa hoặc mạng trong Cloud, hệ thống tự thu thập trạng thái và liên kết trực tiếp tới trang tài nguyên đó ngay tại đây để bạn kiểm tra nhanh.",
          "When a ticket references a cloud server, volume or network, triage gathers live cues and links straight to that resource's page here for fast inspection.",
        ),
      },
      {
        title: w("Runbook", "Runbooks"),
        target: '[data-tour="ticket-runbook"]',
        path: TICKET_PAGE,
        demoHref: `/tickets/${DEMO_IDS.workTicket}`,
        when: has(P.runbooksExecute),
        side: "right",
        body: w(
          "Một số phiếu (như mở khoá tài khoản) có runbook: một thao tác tự động trên hệ thống thật. Runbook luôn cần người: duyệt đề xuất trước, kiểm tra dữ liệu AI điền, rồi bấm \"Run runbook\". Nếu kết quả chưa rõ, bạn kiểm tra hệ thống đích và xác nhận kèm ghi chú.\n\nPhiếu không có runbook thì không có mục này.",
          "Some tickets (an account unlock, say) come with a runbook: an automated action on a real system. A runbook always needs a person: approve the proposal first, check the data the AI filled in, then press \"Run runbook\". If the outcome is unclear, check the target system and confirm with a note.\n\nTickets without a runbook have no such section.",
        ),
      },
      {
        title: w("Khi bạn nghỉ", "When you're away"),
        href: "/me/availability",
        target: "main",
        body: w(
          "Tắt \"Available for new tickets\" để không được giao phiếu mới, hoặc đặt lịch nghỉ (từ ngày, đến ngày, ghi chú) với \"Add leave\". Trong thời gian nghỉ, phiếu mới đi cho người khác trong nhóm.",
          "Turn off \"Available for new tickets\" to stop new assignments, or book leave (from, to, note) with \"Add leave\". While you're away, new tickets go to someone else on the team.",
        ),
      },
    ],
  },

  {
    id: "board",
    title: w("Bảng kéo thả", "The board"),
    summary: w(
      "Xem phiếu theo cột trạng thái và kéo thả để chuyển trạng thái.",
      "See tickets as columns by status and drag them to move.",
    ),
    audience: has(P.ticketsAllCategories),
    steps: [
      {
        title: w("Bảng", "The board"),
        href: "/board",
        target: HEADER,
        body: w(
          "Mỗi cột là một trạng thái của quy trình, mỗi thẻ là một phiếu. Kéo thẻ sang cột khác để chuyển trạng thái; cột không chuyển được sẽ mờ đi khi bạn kéo.",
          "Each column is a workflow status and each card a ticket. Drag a card to another column to move it; columns it can't move to fade while you drag.",
        ),
      },
      {
        title: w("Chọn quy trình", "Pick a workflow"),
        target: '[aria-label="Workflow"]',
        body: w(
          "Mỗi danh mục có thể dùng một quy trình riêng. Chọn quy trình để xem các cột của nó.",
          "Each category can use its own workflow. Pick one to see its columns.",
        ),
      },
      {
        title: w("Lọc", "Filter"),
        target: '[aria-label="Filter tickets"]',
        body: w(
          "Gõ để chỉ hiện thẻ khớp mã hoặc tiêu đề. \"Hide empty triage columns\" ẩn các cột phân loại trống.",
          "Type to show only cards matching an id or subject. \"Hide empty triage columns\" hides empty triage columns.",
        ),
      },
      {
        title: w("Kéo để chuyển", "Drag to move"),
        target: "main section",
        side: "right",
        body: w(
          "Kéo một thẻ sang cột sáng. Nếu bước chuyển cần thêm thông tin (như ghi chú giải quyết), một hộp thoại hỏi bạn trước khi chuyển. Bấm tiêu đề thẻ để mở phiếu.",
          "Drag a card onto a lit column. If the move needs more (a resolution note, say), a dialog asks before moving. Click a card's subject to open the ticket.",
        ),
      },
      {
        title: w("Sửa quy trình", "Edit the workflow"),
        target: "main header a, main header button",
        text: "Edit workflow",
        when: has(P.workflowsManage),
        body: w(
          "Quản lý có thể mở trình sửa quy trình ngay từ đây. Xem hướng dẫn \"Quy trình\".",
          "Managers can open the workflow editor from here. See the \"Workflows\" guide.",
        ),
      },
    ],
  },

  {
    id: "sla",
    title: w("Theo dõi SLA", "Track SLAs"),
    summary: w(
      "Phiếu nào sắp trễ, phiếu nào đã trễ, và đồng hồ SLA chạy thế nào.",
      "Which tickets are about to be late, which are late, and how SLA clocks run.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("SLA là gì", "What an SLA is"),
        body: w(
          "Mỗi phiếu có hai đồng hồ: phản hồi (đến lần trả lời công khai đầu tiên) và giải quyết (đến khi phiếu được giải quyết). Đồng hồ chỉ chạy trong giờ làm việc theo lịch của chính sách, và tạm dừng khi phiếu chờ người gửi hoặc gắn với một sự cố.",
          "Every ticket has two clocks: response (to the first public reply) and resolution (to resolved). They run only in business hours on the policy's calendar, and pause while the ticket waits on the requester or is linked to an incident.",
        ),
      },
      {
        title: w("Phiếu có nguy cơ trễ", "At risk and breached"),
        href: "/sla",
        target: HEADER,
        body: w(
          "Phiếu có đồng hồ đã dùng từ 75 % thời hạn trở lên, sớm hạn nhất trước, cập nhật mỗi phút. Lọc theo nhóm, hoặc theo mức At risk / Breached.",
          "Tickets whose clock has used 75 % of its target or more, earliest due first, updated every minute. Filter by team, or by At risk / Breached.",
        ),
      },
      {
        title: w("Mở phiếu", "Open the ticket"),
        target: TABLE,
        side: "top",
        body: w(
          "Bấm mã phiếu để mở và xử lý. Trên trang phiếu, ô SLA trong Details cho biết còn bao lâu. Người phụ trách và trưởng nhóm được báo khi phiếu sắp trễ và khi đã trễ.",
          "Click a ticket id to open and work it. On the ticket, the SLA badge under Details shows the time left. The owner and team lead are notified when it's close and when it's late.",
        ),
      },
    ],
  },

  {
    id: "sla-admin",
    title: w("Cấu hình SLA", "Set up SLAs"),
    summary: w(
      "Chính sách SLA: soạn và bật chính sách; lịch làm việc và ngày nghỉ.",
      "SLA policies: drafting and activating them; business calendars and holidays.",
    ),
    audience: (u) => can(u, P.slaManage) || can(u, P.slaActivate),
    steps: [
      {
        title: w("Chính sách SLA", "SLA policies"),
        href: "/admin/settings/sla",
        target: HEADER,
        body: w(
          "Mỗi chính sách đặt thời hạn phản hồi và giải quyết (tính bằng phút làm việc) cho một danh mục và độ ưu tiên, trên một lịch làm việc. Chính sách đầu tiên theo thứ tự khớp với phiếu sẽ được dùng.",
          "Each policy sets response and resolution targets (in business minutes) for a category and priority, on a calendar. The first active policy by order that matches a ticket wins.",
        ),
      },
      {
        title: w("Tạo bản nháp", "Draft a policy"),
        target: "main button",
        text: "New policy draft",
        when: has(P.slaManage),
        body: w(
          "\"New policy draft\" mở biểu mẫu: thứ tự, danh mục, độ ưu tiên, hai thời hạn và lịch. \"Preview\" cho biết phiếu nào sẽ khớp. \"Save draft\" lưu bản nháp; nó chưa có hiệu lực.\n\nĐể sửa một chính sách đang chạy, dùng \"Draft a change\" ở dòng đó; \"Retire\" để ngừng nó.",
          "\"New policy draft\" opens the form: order, category, priority, both targets and the calendar. \"Preview\" shows which tickets would match. \"Save draft\" keeps it as a draft; it isn't live yet.\n\nTo change a live policy, use \"Draft a change\" on its row; \"Retire\" ends it.",
        ),
      },
      {
        title: w("Bật chính sách", "Activate a policy"),
        target: TABLE,
        side: "top",
        body: w(
          "Quản trị quy trình hoặc quản lý soạn bản nháp; bản nháp có hiệu lực khi họ bấm \"Activate\" (hoặc \"Save and activate\"). Đồng hồ đang chạy giữ thời hạn cũ; phiếu mới dùng chính sách mới.",
          "A workflow admin or manager drafts; the draft takes effect when they press \"Activate\" (or \"Save and activate\"). Running clocks keep their targets; new tickets use the new policy.",
        ),
      },
      {
        title: w("Lịch làm việc", "Business calendars"),
        href: "/admin/settings/sla/calendars",
        target: HEADER,
        body: w(
          "Giờ làm việc từng ngày trong tuần, ví dụ 08:00–17:30; nhiều khoảng cách nhau bằng dấu phẩy; để trống là nghỉ. Quản trị quy trình sửa lịch; thay đổi áp dụng cho đồng hồ đang chạy ở lần tính lại kế tiếp.",
          "Working hours for each weekday, like 08:00–17:30; several intervals separated by commas; empty means closed. Workflow admins edit them; changes reach running clocks at their next recompute.",
        ),
      },
      {
        title: w("Ngày nghỉ", "Holidays"),
        href: "/admin/settings/sla/holidays",
        target: HEADER,
        body: w(
          "Ngày lễ của từng lịch, do quản trị quy trình thêm. Đồng hồ SLA không chạy trong ngày nghỉ.",
          "Each calendar's public holidays, added by workflow admins. SLA clocks don't run on them.",
        ),
      },
    ],
  },

  {
    id: "incidents",
    title: w("Sự cố diện rộng", "Mass incidents"),
    summary: w(
      "Khi nhiều người báo cùng một lỗi: phát hiện, xác nhận, gửi cập nhật cho mọi người và đóng tất cả cùng lúc.",
      "When many people report the same outage: detect it, confirm it, update everyone, and close every ticket at once.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Danh sách sự cố", "Incidents"),
        href: "/incidents",
        target: HEADER,
        body: w(
          "Khi nhiều phiếu giống nhau đến trong thời gian ngắn, bộ phát hiện đề xuất một sự cố. Nó chỉ đề xuất; người quản lý sự cố xác nhận hoặc bác bỏ.",
          "When many similar tickets arrive in a short time, the detector proposes an incident. It only proposes; an incident manager confirms or dismisses it.",
        ),
      },
      {
        title: w("Khai báo thủ công", "Declare one yourself"),
        target: 'main a[href="/incidents/new"]',
        when: has(P.incidentsManage),
        body: w(
          "Biết trước có sự cố? \"Khai báo sự cố\" mở biểu mẫu: tên, dịch vụ bị ảnh hưởng, danh mục, các phiếu liên quan (mã phiếu cách nhau bởi dấu phẩy) và cập nhật đầu tiên (nội dung tiếng Việt, tiếng Anh tuỳ chọn, giai đoạn, ETA).",
          "Know about an outage already? \"Khai báo sự cố\" opens the form: name, affected service, category, linked tickets (ids separated by commas) and the first update (Vietnamese text, optional English, stage, ETA).",
        ),
      },
      {
        title: w("Mở một sự cố", "Open an incident"),
        target: TABLE,
        side: "top",
        body: w(
          "Bấm vào một sự cố để xem chi tiết. Sự cố được đề xuất nằm trên cùng.",
          "Click an incident to open it. Proposed ones are at the top.",
        ),
      },
      {
        title: w("Xác nhận hoặc bác bỏ", "Confirm or dismiss"),
        target: HEADER,
        path: "^/incidents/(?!new)[^/]+$",
        demoHref: `/incidents/${DEMO_IDS.incident}`,
        mockPhase: "proposed",
        wait: w(
          "Mở một sự cố mẫu trong danh sách, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open a sample incident from the list, or press \"Open sample\" to go on.",
        ),
        body: w(
          "• \"Xác nhận…\": đặt tên, giai đoạn và gửi cập nhật đầu tiên. Mọi phiếu liên quan đang chờ duyệt được duyệt dưới tên bạn, và đồng hồ SLA của chúng tạm dừng.\n• \"Không phải sự cố\": gỡ liên kết, các phiếu chờ duyệt như bình thường.\nCần quyền người quản lý sự cố.",
          "• \"Confirm incident…\": name it, set the stage and send the first update. Every linked ticket waiting for review is approved under your name, and their SLA clocks pause.\n• \"Not an incident…\": unlink, and the tickets go through review as usual.\nNeeds the incident manager capability.",
        ),
      },
      {
        title: w("Số liệu", "At a glance"),
        target: "main section.grid",
        path: "^/incidents/(?!new)[^/]+$",
        demoHref: `/incidents/${DEMO_IDS.incident}`,
        mockPhase: "confirmed",
        side: "top",
        body: w(
          "Các ô cho biết cách phát hiện, số phiếu liên quan, SLA của sự cố và lần cập nhật gần nhất.",
          "The cards show how it was detected, the linked tickets, the incident's SLA and the last update.",
        ),
      },
      {
        title: w("Gửi cập nhật", "Broadcast an update"),
        target: "main h2",
        text: "Broadcast an update",
        closest: "section",
        path: "^/incidents/(?!new)[^/]+$",
        demoHref: `/incidents/${DEMO_IDS.incident}`,
        mockPhase: "confirmed",
        when: has(P.incidentsManage),
        body: w(
          "Viết cập nhật (tiếng Việt, tiếng Anh tuỳ chọn), chọn giai đoạn và ETA (hoặc \"chưa xác định\"), rồi \"Send update\". Mọi người gửi phiếu liên quan đều nhận được, nên không ai phải hỏi lại. Lịch sử cập nhật nằm bên dưới.",
          "Write the update (Vietnamese, optional English), pick the stage and ETA (or unknown), then \"Send update\". Every linked requester gets it, so nobody has to ask. The broadcast history is below.",
        ),
      },
      {
        title: w("Phiếu liên quan", "Linked tickets"),
        target: "main h2",
        text: "Linked",
        closest: "section",
        path: "^/incidents/(?!new)[^/]+$",
        demoHref: `/incidents/${DEMO_IDS.incident}`,
        mockPhase: "confirmed",
        body: w(
          "Các phiếu gắn với sự cố. Phiếu bị gắn nhầm? \"Unlink…\" kèm lý do: phiếu quay lại hàng chờ duyệt và đồng hồ chạy lại.",
          "Tickets linked to the incident. One linked by mistake? \"Unlink…\" with a reason: it goes back to the review queue and its clock runs again.",
        ),
      },
      {
        title: w("Khắc phục xong", "Resolve"),
        target: HEADER,
        path: "^/incidents/(?!new)[^/]+$",
        demoHref: `/incidents/${DEMO_IDS.incident}`,
        mockPhase: "confirmed",
        body: w(
          "\"Mark resolved…\" gửi cập nhật cuối cho mọi người gửi, kèm ghi chú khắc phục công khai. Tích \"Close all\" để chuyển từng phiếu sang đã giải quyết theo quy trình của nó; phiếu nào không chuyển được sẽ được liệt kê và người phụ trách được báo.\n\nLỗi quay lại? \"Reopen…\" sự cố.",
          "\"Mark resolved…\" sends the final update to every requester, with a public resolution note. Tick close-all to move each ticket to resolved through its own workflow; any that can't move are listed and their owners told.\n\nCame back? \"Reopen…\" the incident.",
        ),
      },
    ],
  },

  {
    id: "kb",
    title: w("Trang trợ giúp", "Help pages"),
    summary: w(
      "Tìm trang, xem trang nào được dùng để trả lời tự động, và đồ thị liên kết giữa các trang.",
      "Find pages, see which may be used for automatic answers, and the links between pages.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Kho trang trợ giúp", "The help pages"),
        href: "/kb",
        target: H1,
        body: w(
          "Đây là nguồn tri thức mà Trợ lý AI (Chat Assistant) trích dẫn khi trả lời người dùng. Chỉ các trang đã được quản lý cấp quyền mới được phép dùng để trả lời tự động trong Chat.",
          "This is the knowledge base the Chat Assistant cites when answering users. Only pages authorised by a manager may be used for automatic answers in Chat.",
        ),
      },
      {
        title: w("Tìm và lọc", "Search and filter"),
        target: '[aria-label="Search help pages"]',
        body: w(
          "Tìm theo tiêu đề hoặc slug; chọn danh mục bên cạnh để thu hẹp.",
          "Search by title or slug; pick a category beside it to narrow down.",
        ),
      },
      {
        title: w("Quyền trả lời tự động", "Automatic answers"),
        target: TABLE,
        side: "top",
        body: w(
          "Cột \"Automatic answers\" cho biết trang có được dùng để trả lời tự động không, cột Risk là mức rủi ro. Chỉ quản lý cấp quyền, trong Admin, và quyền gắn với đúng nội dung họ đã đọc: trang bị sửa thì mất quyền đến khi được duyệt lại. AI không bao giờ tự cấp quyền.",
          "\"Automatic answers\" says whether a page may be used for automatic answers; Risk is its risk tier. Only a manager grants it, in Admin, and the grant is pinned to the exact text they read: an edited page loses it until approved again. The AI can never grant it.",
        ),
      },
      {
        title: w("Sửa, gỡ và đồ thị", "Edit, retire and graph"),
        target: TABLE,
        side: "top",
        body: w(
          "Mỗi dòng có liên kết: Edit và Retire tạo bản nháp (cho biên tập viên), Graph mở đồ thị trang: các trang nó trỏ đến và được trỏ từ, mà AI dùng để mở rộng tìm kiếm. Biên tập viên sửa liên kết sai ở đó.",
          "Each row has links: Edit and Retire start a draft (for editors); Graph opens the page graph: the pages it points to and from, which the AI follows to widen a search. Editors correct a wrong link there.",
        ),
      },
    ],
  },

  {
    id: "kb-drafts",
    title: w("Viết và sửa trang trợ giúp", "Write and change help pages"),
    summary: w(
      "Từ bản nháp đến trang xuất bản: viết, xem trước, gửi duyệt, một người khác duyệt, và tìm chủ đề còn thiếu.",
      "From draft to published page: write, preview, submit, a second person reviews, and find missing topics.",
    ),
    audience: has(P.kbDraftsManage),
    steps: [
      {
        title: w("Bản nháp", "Drafts"),
        href: "/kb/drafts",
        target: HEADER,
        body: w(
          "Không ai sửa thẳng một trang trợ giúp. Mọi thay đổi (trang mới, sửa, gỡ) là một bản nháp, và một người khác phải duyệt trước khi nó được xuất bản. Lọc theo trạng thái để xem bản nháp chờ bạn duyệt.",
          "Nobody edits a help page directly. Every change (new page, edit, retire) is a draft, and someone else must approve it before it's published. Filter by state to find drafts waiting for your review.",
        ),
      },
      {
        title: w("Bắt đầu một bản nháp", "Start a draft"),
        target: 'main a[href="/kb/drafts/new"]',
        body: w(
          "Tạo trang mới ở đây. Để sửa hay gỡ một trang có sẵn, dùng Edit / Retire ở dòng của trang đó trong danh sách trang. Điền tiêu đề, slug và danh mục.",
          "Start a new page here. To change or retire an existing page, use Edit / Retire on its row in the page list. Fill in the title, slug and category.",
        ),
      },
      {
        title: w("Viết và lưu", "Write and save"),
        target: "main",
        path: "^/kb/drafts/(?!new)[^/]+$",
        demoHref: `/kb/drafts/${DEMO_IDS.draft}`,
        mockPhase: "author",
        wait: w(
          "Mở một bản nháp mẫu trong danh sách, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open a sample draft from the list, or press \"Open sample\" to go on.",
        ),
        side: "top",
        body: w(
          "Viết nội dung bằng Markdown, ghi chú thay đổi và mức rủi ro đề xuất. \"Save draft\" lưu lại; \"Preview chunks\" cho thấy trang được cắt thành các đoạn AI tìm kiếm thế nào. Bản nháp không được AI dùng cho đến khi xuất bản.",
          "Write the body in Markdown, a change note and the proposed risk tier. \"Save draft\" saves; \"Preview chunks\" shows how the page is cut into the passages the AI searches. A draft isn't used by the AI until it's published.",
        ),
      },
      {
        title: w("Gửi duyệt", "Submit for review"),
        target: HEADER,
        path: "^/kb/drafts/(?!new)[^/]+$",
        demoHref: `/kb/drafts/${DEMO_IDS.draft}`,
        mockPhase: "author",
        body: w(
          "\"Send for review\" gửi bản nháp cho người duyệt; \"Withdraw…\" lấy lại để sửa tiếp. Nếu trang gốc đã thay đổi từ khi bạn bắt đầu, bấm \"Update to the current page\" rồi gửi lại.",
          "\"Send for review\" sends it to a reviewer; \"Withdraw…\" takes it back to keep editing. If the live page changed since you started, press \"Update to the current page\" (rebase) and submit again.",
        ),
      },
      {
        title: w("Người khác duyệt", "Someone else reviews"),
        target: "main",
        path: "^/kb/drafts/(?!new)[^/]+$",
        demoHref: `/kb/drafts/${DEMO_IDS.draft}`,
        mockPhase: "reviewer",
        side: "top",
        body: w(
          "Người duyệt (không phải tác giả) so sánh với trang hiện tại, rồi \"Request changes\" kèm nhận xét, hoặc \"Approve and publish\". Xuất bản bản sửa sẽ thu hồi quyền trả lời tự động của trang cho đến khi quản lý đọc và cấp lại.",
          "The reviewer (never the author) compares it with the live page, then \"Request changes\" with a comment, or \"Approve and publish\". Publishing an edit revokes the page's automatic-answer authority until a manager reads it and grants it again.",
        ),
      },
      {
        title: w("Chủ đề còn thiếu", "Missing topics"),
        href: "/kb/gaps",
        target: H1,
        body: w(
          "Mỗi sáng thứ Hai, hệ thống gom các phiếu không tìm được trang phù hợp thành từng cụm chủ đề, kèm tiêu đề mẫu và trang gần nhất. \"Viết trang mới\" hoặc \"Sửa trang\" bắt đầu bản nháp từ cụm đó; ẩn cụm không thuộc phạm vi IT.",
          "Every Monday morning, tickets that found no good page are grouped into topics, with sample subjects and the nearest live page. \"Viết trang mới\" (write a page) or \"Sửa trang\" (edit the page) starts a draft from that topic; hide topics outside IT.",
        ),
      },
    ],
  },

  {
    id: "kb-authority",
    title: w("Cấp quyền trả lời tự động", "Grant automatic-answer authority"),
    summary: w(
      "Đọc trang, chọn mức rủi ro và cấp (hoặc không cấp) quyền dùng trang để trả lời tự động.",
      "Read a page, set its risk tier, and grant (or withhold) its use for automatic answers.",
    ),
    audience: has(P.kbAuthorityQueue),
    steps: [
      {
        title: w("Hàng chờ quyền", "The authority queue"),
        href: "/admin/kb/authority",
        target: HEADER,
        body: w(
          "Trang mới hoặc vừa được sửa chờ ở đây. Khi bạn cấp quyền, mã băm SHA-256 của đúng nội dung bạn đã đọc được ghi lại; nội dung đổi thì quyền mất.",
          "New and freshly edited pages wait here. When you grant, the SHA-256 of the exact text you read is recorded; if the text changes, the grant lapses.",
        ),
      },
      {
        title: w("Đọc nội dung", "Read the text"),
        target: TABLE,
        side: "top",
        body: w(
          "\"Xem nội dung\" mở nội dung trang và phần thay đổi so với bản trước. Đọc hết trước khi quyết định: trang này sẽ được gửi nguyên văn cho người dùng.",
          "\"Xem nội dung\" opens the page and what changed since the last version. Read all of it before deciding: this text goes to users as is.",
        ),
      },
      {
        title: w("Quyết định", "Decide"),
        target: TABLE,
        side: "top",
        body: w(
          "Tích \"Tôi đã đọc nội dung này\", ghi lý do, rồi:\n• \"Cấp quyền trả lời tự động\"\n• \"Không cấp\"\n• \"Đổi mức rủi ro\" (thấp, trung bình, cao)\nBạn có thể chọn nhiều trang rủi ro thấp để duyệt cùng lúc; trang rủi ro cao luôn phải duyệt riêng.",
          "Tick \"Tôi đã đọc nội dung này\" (I have read this text), give a reason, then:\n• \"Cấp quyền trả lời tự động\" (grant)\n• \"Không cấp\" (withhold)\n• \"Đổi mức rủi ro\" (change risk tier: low, medium, high)\nYou can select several low-risk pages to decide together; high-risk pages are always decided one at a time.",
        ),
      },
      {
        title: w("Tất cả trang", "All pages"),
        href: "/admin/kb/pages",
        target: TABLE,
        side: "top",
        body: w(
          "Mọi trang trợ giúp, kể cả trang không nằm trong hàng chờ. \"Allow\" hoặc \"Revoke\" ở một dòng, kèm lý do, để cấp hoặc thu hồi quyền trả lời tự động của trang đó.",
          "Every help page, including ones not in the queue. \"Allow\" or \"Revoke\" on a row, with a reason, grants or withdraws that page's automatic answers.",
        ),
      },
      {
        title: w("Nhật ký quyền", "The authority log"),
        href: "/admin/kb/authority-log",
        target: H1,
        body: w(
          "Mọi lần cấp, thu hồi và đổi mức rủi ro: ai, khi nào, vì sao, cho nội dung nào.",
          "Every grant, revocation and risk change: who, when, why, and for which text.",
        ),
      },
    ],
  },

  {
    id: "security",
    title: w("Xử lý cảnh báo bảo mật", "Handle security alerts"),
    summary: w(
      "Từ cảnh báo đến đóng: xác nhận, báo người gửi, chấm dứt phiên, ghi chú, gỡ chặn; kèm nhật ký xem dữ liệu cá nhân.",
      "From alert to close: acknowledge, notify the requester, end sign-ins, note, release; plus the personal-data access log.",
    ),
    audience: has(P.securityQueue),
    steps: [
      {
        title: w("Cảnh báo", "Alerts"),
        href: "/security/alerts",
        target: HEADER,
        body: w(
          "Mức nghiêm trọng trước, rồi cũ nhất. Hạn xác nhận: nghiêm trọng 1 giờ làm việc, cao 4 giờ, trung bình 1 ngày làm việc. Cùng loại trên cùng phiếu (hoặc người) trong 60 phút được gộp vào một cảnh báo.",
          "Severity first, then oldest. Acknowledge within: critical 1 business hour, high 4, medium 1 business day. The same kind on the same ticket (or user) within 60 minutes adds to one alert.",
        ),
      },
      {
        title: w("Mở cảnh báo", "Open an alert"),
        target: TABLE,
        side: "top",
        body: w("Lọc theo trạng thái, mức độ hoặc người được giao, rồi bấm Open.", "Filter by state, severity or assignee, then press Open."),
      },
      {
        title: w("Hành động đầu tiên", "First actions"),
        target: "main header",
        path: "^/security/alerts/[^/]+$",
        demoHref: `/security/alerts/${DEMO_IDS.alert}`,
        wait: w(
          "Mở một cảnh báo mẫu trong bảng, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open a sample alert from the table, or press \"Open sample\" to go on.",
        ),
        body: w(
          "• \"Acknowledge\": nhận cảnh báo, dừng đồng hồ xác nhận.\n• \"Notify requester\": báo người gửi (ví dụ đổi mật khẩu đã lộ).\n• \"End sign-ins\": chấm dứt các phiên đăng nhập của người liên quan.",
          "• \"Acknowledge\": take the alert; stops the acknowledge clock.\n• \"Notify requester\": tell the requester (to change a leaked password, say).\n• \"End sign-ins\": end the person's active sessions.",
        ),
      },
      {
        title: w("Ghi chú và đóng", "Note and close"),
        target: "main",
        path: "^/security/alerts/[^/]+$",
        demoHref: `/security/alerts/${DEMO_IDS.alert}`,
        side: "top",
        body: w(
          "Ghi chú được che dữ liệu cá nhân. Để đóng, chọn kết quả và lý do: \"Release and close\" gỡ chặn phiếu để quy trình tiếp tục, \"Close, keep blocked\" giữ phiếu bị chặn. \"Assign\" giao cảnh báo cho người bảo mật khác. Đóng nhầm? Mở lại kèm lý do.",
          "Notes are masked. To close, pick the resolution and a reason: \"Release and close\" lets the blocked ticket carry on; \"Close, keep blocked\" keeps it held. \"Assign\" hands the alert to another security person. Closed too soon? Reopen it with a reason.",
        ),
      },
      {
        title: w("Nhật ký xem dữ liệu cá nhân", "PII access log"),
        href: "/security/access-log",
        target: HEADER,
        body: w(
          "Mỗi lần ai đó xem giá trị thật của dữ liệu bị che: ai, phiếu nào, khi nào, lý do. Lọc rồi \"Export CSV\" để kiểm tra.",
          "Every time someone revealed a masked value: who, which ticket, when, and why. Filter, then \"Export CSV\" for an audit.",
        ),
      },
      {
        title: w("Nút tắt tự động hoá", "The automation off switch"),
        href: "/admin/settings/rollout",
        target: HEADER,
        body: w(
          "Trang này nằm trong Admin (Governance → Rollout). Thấy tự động hoá làm sai? Bạn có thể \"Turn off\" một nhánh ngay lập tức, chỉ một người là đủ. Một quản lý bật lại.",
          "This page is in Admin (Governance → Rollout). See automation going wrong? You can \"Turn off\" a branch at once, alone. One manager turns it back on.",
        ),
      },
    ],
  },

  {
    id: "teams",
    title: w("Hàng chờ của nhóm", "Team queues"),
    summary: w(
      "Nhận phiếu từ hàng chờ nhóm, xem khối lượng việc, và (quản lý) cấu hình nhóm.",
      "Take tickets from your team's queue, see workload, and (managers) set up teams.",
    ),
    audience: (u) => hasTeam(u) || can(u, P.teamsManage),
    steps: [
      {
        title: w("Nhóm của bạn", "Your team"),
        target: '[data-tour="nav-teams"]',
        side: "right",
        body: w(
          "Mỗi danh mục thuộc đúng một nhóm. Phiếu được giao cho nhóm, rồi cho người ít việc nhất đang có mặt, hoặc nằm trong hàng chờ nhóm nếu chưa ai nhận.",
          "Every category belongs to exactly one team. A ticket goes to the team, then to the least-loaded available member, or waits in the team queue.",
        ),
      },
      {
        title: w("Hàng chờ", "The queue"),
        path: "^/teams/[^/]+$",
        demoHref: (u) => `/teams/${u.teams?.[0]?.team ?? DEMO_IDS.teamFallback}`,
        wait: w(
          "Mở nhóm của bạn trong mục Teams ở thanh bên, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open your team under Teams in the sidebar, or press \"Open sample\" to go on.",
        ),
        target: TABLE,
        side: "top",
        body: w(
          "Tích \"Unassigned only\" để chỉ xem phiếu chưa ai nhận, rồi bấm \"Take\" để nhận. Nếu ai đó nhận trước bạn, trang báo cho bạn.",
          "Tick \"Unassigned only\" to see tickets nobody has, then press \"Take\". If someone takes it first, you're told.",
        ),
      },
      {
        title: w("Khối lượng việc", "Workload"),
        target: 'main a[href$="/workload"]',
        path: "^/teams/[^/]+$",
        demoHref: (u) => `/teams/${u.teams?.[0]?.team ?? DEMO_IDS.teamFallback}`,
        body: w(
          "Mỗi người trong nhóm đang giữ bao nhiêu phiếu, có đang nghỉ không, và giới hạn phiếu mở mỗi người.",
          "How many tickets each member holds, who's away, and the per-member open limit.",
        ),
      },
      {
        title: w("Cấu hình nhóm", "Set up teams"),
        href: "/admin/settings/teams",
        target: HEADER,
        when: has(P.teamsManage),
        body: w(
          "\"New team\" tạo nhóm: tên, danh mục sở hữu, cách giao (ít việc nhất…), giới hạn mỗi người và nhóm dự phòng (nhận danh mục chưa ai sở hữu). Bấm tên nhóm để mở trang của nhóm: thêm, bớt thành viên và trưởng nhóm. Thẻ People bên cạnh đặt vai trò và quyền của từng người. Mỗi lần lưu cần lý do và được ghi nhật ký.",
          "\"New team\" creates one: name, owned categories, assignment strategy (fewest open tickets…), per-member cap and fallback (gets categories no team owns). Click a team to open its page and add or remove members and leads. The People tab next to it sets each person's base role; add-on roles are granted on their record. Every save needs a reason and is logged.",
        ),
      },
    ],
  },

  {
    id: "reports",
    title: w("Số liệu và báo cáo", "Dashboard and reports"),
    summary: w(
      "Chất lượng quyết định của AI, SLA, nhóm, người duyệt, trang trợ giúp, mức hài lòng, và xuất CSV.",
      "AI decision quality, SLA, teams, reviewers, help pages, satisfaction, and CSV export.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Dashboard", "Dashboard"),
        href: "/admin/dashboard",
        target: H1,
        when: has(P.reportsDashboard),
        body: w(
          "Ba chỉ số chính nằm trên cùng:\n• Automation, live: tỷ lệ phiếu được tự chuyển nhóm thực tế và tỷ lệ \"would have\" (nếu nhánh shadow đang bật) — chỉ dùng để theo dõi, không phải chỉ tiêu ép chạy.\n• Resolution SLA: tỷ lệ phiếu giải quyết đúng hạn (không tính phiếu gắn sự cố diện rộng).\n• Waiting for review: số phiếu đang chờ duyệt cùng thời gian chờ p50 / p95.",
          "Three headline cards sit at the top:\n• Automation, live: live auto-routed share alongside the \"would have\" shadow rate — shown for visibility, never as a target.\n• Resolution SLA: share of tickets resolved on time (excluding incident-linked tickets).\n• Waiting for review: current queue depth plus p50 / p95 wait time.",
        ),
      },
      {
        title: w("Chất lượng, hệ thống và người duyệt", "Quality, system & reviewers"),
        target: "main",
        when: has(P.reportsDashboard),
        side: "top",
        body: w(
          "• Quality of AI decisions: tỷ lệ người duyệt sửa (Overridden), chuyển nhóm (Rerouted) và từ chối trả lời (Refused to answer).\n• System: độ trễ phân loại p50/p95, chi phí AI/phiếu và tỷ lệ lần chạy giảm cấp (Degraded runs).\n• Reviewers: tốc độ và tỷ lệ đồng ý của từng người duyệt — hệ thống gắn cờ nếu trung vị dưới 10 giây (\"may not be reading\").",
          "• Quality of AI decisions: rates of Overridden, Rerouted and Refused to answer.\n• System: triage latency p50/p95, AI cost per ticket and Degraded runs.\n• Reviewers: approve rate and median time per reviewer — median under 10 s is flagged as \"may not be reading\".",
        ),
      },
      {
        title: w("Báo cáo", "Reports"),
        href: "/admin/reports",
        target: "main",
        side: "top",
        body: w(
          "Mỗi tab là một báo cáo, hiện theo vai trò của bạn: SLA, Nhóm, Người duyệt, KB, CSAT (mức hài lòng), Sẵn sàng triển khai, Bảo mật, Sự cố, Thông báo. Số liệu được tính lại mỗi đêm.",
          "Each tab is a report, shown by your role: SLA, Teams, Reviewers, KB, CSAT (satisfaction), Rollout readiness, Security, Incidents, Notifications. Figures are rebuilt nightly.",
        ),
      },
      {
        title: w("Xuất CSV", "Export"),
        target: "main button",
        text: "Export CSV",
        body: w(
          "\"Xuất CSV\" tải đúng dữ liệu bạn đang lọc. Quản lý cũng nhận tóm tắt qua email mỗi tuần.",
          "\"Export CSV\" downloads exactly what you've filtered. Managers also get a weekly email summary.",
        ),
      },
      {
        title: w("Cảnh báo bảo mật (tóm tắt)", "Security alerts summary"),
        href: "/admin/security/summary",
        target: H1,
        when: (u) => canEverywhere(u, P.reportsTeams),
        body: w(
          "Quản lý chỉ thấy số lượng cảnh báo theo loại trong 30 ngày, không thấy chi tiết. Chi tiết thuộc về nhóm bảo mật.",
          "Managers see only alert counts by kind over 30 days, never the details. Those belong to the security team.",
        ),
      },
    ],
  },

  {
    id: "rollout",
    title: w("Bật / tắt tự động chuyển nhóm", "Automation rollout"),
    summary: w(
      "Cờ triển khai auto_route, cổng chất lượng P3, nút tắt khẩn cấp và tệp ngưỡng đang chạy.",
      "The auto_route rollout flag, P3 quality gate, instant off switch, and loaded thresholds.",
    ),
    audience: (u) => can(u, P.rolloutRead) || can(u, P.rolloutOn) || can(u, P.rolloutOff),
    steps: [
      {
        title: w("Cờ tự động chuyển nhóm (auto_route)", "The auto_route flag"),
        href: "/admin/settings/rollout",
        target: HEADER,
        body: w(
          "Nhánh tự động của bộ phân loại là auto_route (tự đưa phiếu thẳng về nhóm sở hữu khi đủ tin cậy). Mặc định cờ này bắt đầu ở trạng thái BẬT; khi bị tắt, các quyết định auto_route rơi về chế độ shadow (ghi nhận lại nhưng vẫn đi qua hàng chờ người duyệt).",
          "Triage's automated branch is auto_route (sending confident tickets straight to the owning team). It starts ON by default; when turned off, auto_route decisions run in shadow mode (recorded, while people still review the ticket).",
        ),
      },
      {
        title: w("Bật, tắt và cổng chất lượng", "Turn on, turn off & quality gate"),
        target: "main",
        side: "top",
        body: w(
          "• Turn off: chỉ cần MỘT người (kể cả nhóm bảo mật) và có hiệu lực ngay lập tức.\n• Turn on…: một quản lý bật lại kèm lý do; nhánh được kiểm tra theo cổng P3 (ví dụ tỷ lệ chuyển lại reroute rate < 15 % trong 14 ngày trên quyết định shadow) — nếu cổng chưa đạt thì phải nhập lý do vượt cổng.\n• Runbook không có cờ: luôn bắt buộc người duyệt.",
          "• Turn off: takes ONE person (including security) and takes effect immediately.\n• Turn on…: one manager turns it back on with a reason; the P3 gate checks shadow quality (e.g. reroute rate < 15 % over 14 days) — turning on with an unmet gate requires an override reason.\n• Runbooks have no flag: they always require a human.",
        ),
      },
      {
        title: w("Ngưỡng", "Thresholds"),
        href: "/admin/settings/thresholds",
        target: HEADER,
        body: w(
          "Mọi con số điều chỉnh được nằm trong một tệp duy nhất (thresholds.yaml), hiện ở đây đúng như core-api đã nạp. Tệp chỉ đổi qua pull request với phiên bản mới; mỗi quyết định ghi lại đúng phiên bản ngưỡng nó đã dùng.",
          "Every tunable number lives in one file (thresholds.yaml), shown here as core-api loaded it. It changes by pull request under a new version; every decision records the exact threshold version it ran under.",
        ),
      },
    ],
  },

  {
    id: "workflows",
    title: w("Quy trình", "Workflows"),
    summary: w(
      "Hướng dẫn chuyên sâu để xây ngay một quy trình hoàn chỉnh: quy tắc vào & thử nghiệm, trạng thái & cổng chặn Before/After, tự động hoá sự kiện + bộ đếm chờ nhiều tầng, và trường tuỳ chỉnh.",
      "End-to-end guide to building a sophisticated workflow right away: entry rules & simulator, statuses, checks & blocking Before/After gates, multi-stage event + idle timer automation, and custom fields.",
    ),
    audience: has(P.workflowsManage),
    steps: [
      {
        title: w("Kiến trúc & thứ tự xây quy trình", "Architecture & build order"),
        href: "/admin/settings/workflows",
        target: HEADER,
        body: w(
          "Quy trình điều phối toàn bộ vòng đời phiếu sau phân loại. Các trạng thái phân loại luôn có sẵn (chỉ pipeline mới đưa phiếu vào đó); phần bạn thiết kế là chặng xử lý của đội IT.\n\nThứ tự xây nhanh một quy trình chuẩn:\n1. Tạo trường tuỳ chỉnh (Fields)\n2. Vẽ trạng thái (Statuses) & nối bước chuyển + điều kiện chặn (Checks)\n3. Gắn quy tắc vào (Entry rules) & kiểm thử bằng Preview\n4. Bật tự động hoá (Event rules + Idle timers).",
          "Workflows orchestrate a ticket's entire post-triage lifecycle. Triage statuses are built in (only the pipeline moves tickets into them); you design how staff work the ticket.\n\nRecommended order to build a sophisticated workflow:\n1. Define custom Fields\n2. Draw Statuses, Transitions & Checks\n3. Set Entry rules & verify with Preview\n4. Layer on Event rules + Idle timers.",
        ),
      },
      {
        title: w("Tạo quy trình & chọn chính sách chuyển", "Create & pick a move policy"),
        href: "/admin/settings/workflows",
        target: "main button",
        text: "New workflow",
        body: w(
          "Bấm \"New workflow\", đặt tên và chọn chính sách chuyển:\n• Only the transitions you define (chặt chẽ — khuyên dùng): ép phiếu đi đúng mũi tên đã vẽ và kiểm tra đầy đủ điều kiện (Checks) trước khi chuyển.\n• Any status to any status (mở): chuyển tự do giữa mọi trạng thái, phù hợp quy trình linh hoạt.",
          "Press \"New workflow\", name it, and choose its move policy:\n• Only the transitions you define (strict — recommended for SOPs): enforces your drawn arrows and required checks before any move.\n• Any status to any status (open): lets staff jump to any status freely.",
        ),
      },
      {
        title: w("Danh sách quy trình & cột Starts on", "Workflow list & Starts on"),
        href: "/admin/settings/workflows",
        target: TABLE,
        side: "top",
        body: w(
          "Hệ thống có thể chạy nhiều quy trình song song (ví dụ Standard IT Support cho phiếu thường và High Priority Escalation cho P1).\n\nCột \"Starts on\" tóm tắt các quy tắc vào đang bật; quy trình gắn nhãn Default nhận mọi phiếu không khớp quy tắc riêng nào. Phiếu đã vào quy trình sẽ không bị đổi khi bạn sửa quy tắc sau đó.",
          "Several workflows can run side by side (e.g. Standard IT Support alongside High Priority Escalation for P1).\n\n\"Starts on\" summarizes each workflow's active entry rules; the Default workflow catches everything unmatched. Changing rules never pulls tickets already inside a workflow.",
        ),
      },
      {
        title: w("Kiểm thử chọn quy trình (Preview)", "Test routing with Trigger Preview"),
        href: "/admin/settings/workflows",
        target: '[data-tour="wf-trigger-preview"]',
        side: "top",
        body: w(
          "Dùng bộ thử nghiệm này trước khi bật quy tắc vào mới:\n• Chọn tổ hợp Category + How it was handed off + Priority để xem phiếu sẽ vào quy trình nào.\n• Quy tắc đặt nhiều tiêu chí hơn (cụ thể hơn) luôn thắng; nếu hai quy trình ngang nhau trên cùng một loại phiếu, hệ thống sẽ báo trùng và từ chối lưu.\n• Tích \"Count inactive entry rules\" để thử quy tắc nháp trước khi bật thật.",
          "Use this simulator before turning new entry rules on:\n• Pick any Category + Handoff branch + Priority to see which workflow wins.\n• More specific rules (more keys set) always win; if two workflows tie on any ticket, saving is refused.\n• Tick \"Count inactive entry rules\" to dry-run draft rules safely.",
        ),
      },
      {
        title: w("Sơ đồ trạng thái & Counts as", "Status diagram & Counts as"),
        target: '[data-tour="wf-canvas"]',
        path: "^/admin/settings/workflows/[^/]+$",
        demoHref: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=diagram`,
        wait: w(
          "Bấm tên một quy trình mẫu trong bảng, hoặc bấm \"Mở mục mẫu\" để vào trình sửa.",
          "Click a sample workflow in the table, or press \"Open sample\" to open the editor.",
        ),
        side: "left",
        body: w(
          "Mỗi ô là một trạng thái với thuộc tính \"Counts as\" quyết định hành vi hệ thống (bạn đặt tên hiển thị tuỳ ý):\n• Not started: chưa nhận xử lý; đồng hồ SLA chưa chạy.\n• In progress: đang xử lý; đồng hồ SLA chạy và tính vào khối lượng việc.\n• Resolved: đã giải quyết; dừng đồng hồ SLA và ghi nhận vào báo cáo.\n\nKéo từ 1 trong 8 điểm nối ở cạnh ô sang ô khác để vẽ bước chuyển; nhấp đúp bất kỳ ô hay mũi tên nào để mở hộp thoại sửa.",
          "Each box is a status whose \"Counts as\" kind drives system behavior regardless of display name:\n• Not started: not picked up yet; SLA doesn't run.\n• In progress: active work; SLA runs and counts toward workload.\n• Resolved: stops SLA clocks and counts as completed in reports.\n\nDrag from any of the 8 edge handles to connect a transition; double-click any box or arrow to edit.",
        ),
      },
      {
        title: w("Thanh công cụ: Entry rule, Trạng thái & Thứ tự cột", "Canvas toolbar: entry rules, statuses & order"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=diagram`,
        target: '[data-tour="wf-toolbar"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "bottom",
        body: w(
          "• Add entry rule: tạo quy tắc đưa phiếu vào quy trình này (có thể tắt Active để giữ dạng nháp; luôn yêu cầu ghi lý do).\n• Add status: thêm trạng thái mới, chọn màu, Counts as và hành động On enter.\n• Add transition: tạo bước chuyển 1 chiều hoặc 2 chiều (↔) bằng biểu mẫu.\n• Reorder: sắp xếp thứ tự cột sẽ hiển thị trên Bảng kéo thả (Board).\n• Show/Hide unused triage: ẩn bớt các trạng thái phân loại chưa dùng cho sơ đồ gọn.",
          "• Add entry rule: define which tickets enter this workflow (toggle Active off to draft; always requires a reason).\n• Add status: create a status with color, Counts as, and On-enter actions.\n• Add transition: create one-way or bidirectional (↔) moves via form.\n• Reorder: sets left-to-right column order on the Kanban Board.\n• Show/Hide unused triage: keep unused triage statuses out of the way.",
        ),
      },
      {
        title: w("Chi tiết Trạng thái: On enter, ⚡ & ⏱", "Status inspector: On enter, rules & timers"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=diagram&select=status:st-waiting`,
        target: '[data-tour="wf-inspector"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "left",
        body: w(
          "Đang chọn trạng thái \"Waiting on requester\". Khi bấm bất kỳ trạng thái nào, thanh chi tiết cho phép bạn cấu hình:\n• On enter: hành động tự chạy mỗi khi phiếu bước vào trạng thái này (ví dụ tự đăng bình luận nhắc người gửi, gửi email, gán nhóm hoặc đổi độ ưu tiên).\n• Event rules (⚡) & Idle timers (⏱): các tự động hoá gắn riêng cho trạng thái này.\n• Moves: toàn bộ mũi tên đi vào và đi ra — bấm vào một mũi tên để nhảy sang cấu hình bước chuyển.",
          "\"Waiting on requester\" is selected. Clicking any status opens its controls:\n• On enter: actions that run automatically every time a ticket enters (e.g. post a public prompt, send email, assign team, or change priority).\n• Event rules (⚡) & Idle timers (⏱): automation scoped specifically to this status.\n• Moves: all incoming and outgoing arrows — click any move to inspect it.",
        ),
      },
      {
        title: w("Chi tiết Bước chuyển: Checks, cổng Before & {{biến}}", "Transition inspector: checks, Before gates & {{placeholders}}"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=diagram&select=transition:tr-3`,
        target: '[data-tour="wf-inspector"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "left",
        body: w(
          "Đang chọn bước chuyển \"Resolve ticket\" (In progress → Resolved):\n• Checks: ép nhân viên điền đủ trường trước khi chuyển (ví dụ Resolution summary & Root cause đều Required; hỗ trợ min_length, pattern regex, before_sla, must_be_checked, valid_url…).\n• Actions — Before vs After: hành động \"Before\" chạy trước khi đổi trạng thái. Riêng Call webhook và Trigger n8n là hành động CHẶN (blocking): phiếu giữ trạng thái chờ cho đến khi hệ thống ngoài phản hồi thành công (dùng làm cổng phê duyệt tự động!). \"After\" chạy ngay sau khi chuyển (Send email, Set field, Change workflow…).\n• Placeholders: dùng {{ticket.id}}, {{ticket.reporterEmail}}, {{field.Root cause}} trong nội dung và JSON.",
          "\"Resolve ticket\" (In progress → Resolved) is selected:\n• Checks: gate the move on custom fields (here both Resolution summary and Root cause are Required; supports min_length, regex pattern, before_sla, must_be_checked, valid_url…).\n• Before vs After actions: \"Before\" runs prior to moving. Call webhook and Trigger n8n are BLOCKING gates — the ticket waits until the external system approves/responds before completing the move! \"After\" runs once moved (Send email, Set field, Change workflow…).\n• Placeholders: embed {{ticket.id}}, {{ticket.reporterEmail}}, {{field.Root cause}} in any text or JSON string.",
        ),
      },
      {
        title: w("Chính sách chuyển, Mặc định & Kiểm tra trên Board", "Move policy, Default & test on Board"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=diagram`,
        target: '[data-tour="wf-header-actions"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "bottom",
        body: w(
          "• Chuyển nhanh giữa \"Only the drawn transitions\" (chặt chẽ) và \"Any status to any status\" (mở) mà không mất các mũi tên đã vẽ.\n• Make default đặt quy trình làm mặc định cho phiếu không khớp quy tắc riêng.\n• Open board mở ngay Bảng kéo thả theo quy trình này để kiểm chứng thứ tự cột, các cột bị làm mờ khi kéo, và hộp thoại Checks.",
          "• Toggle between \"Only the drawn transitions\" (strict) and \"Any status to any status\" (open) without losing your drawn arrows.\n• Make default sets this workflow as the fallback for unmatched tickets.\n• Open board launches this workflow's Kanban board so you can verify column order, allowed targets, and check dialogs live.",
        ),
      },
      {
        title: w("Tự động hoá: Quy tắc sự kiện & Điều kiện", "Automation: event rules & conditions"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=automation`,
        target: '[data-tour="wf-event-rules"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "top",
        body: w(
          "Quy tắc sự kiện (Event rules) chạy chuỗi hành động có thứ tự mỗi khi một sự kiện xảy ra (ticket.requester_replied, ticket.idle, sla.breached, ticket.reopened, ticket.rated_low, runbook.finished…):\n• Phạm vi (Scope): giới hạn trong 1 trạng thái (như Waiting on requester) hoặc mọi trạng thái (Any status).\n• Điều kiện (Conditions): lọc theo ticket.priority, ticket.customer_tier, field.<tên trường>, data.occurrence… với các toán tử eq, in, gte, contains, not_empty.\n• Hành động mạnh: kết hợp Set field → Move status, hoặc dùng Change workflow để chuyển thẳng phiếu P1 trễ SLA sang quy trình High Priority Escalation!",
          "Event rules run ordered actions whenever a domain event commits (ticket.requester_replied, ticket.idle, sla.breached, ticket.reopened, ticket.rated_low, runbook.finished…):\n• Scope: limit to one status (like Waiting on requester) or Any non-triage status.\n• Conditions: match ticket.priority, ticket.customer_tier, field.<name>, data.occurrence… using eq, in, gte, contains, not_empty.\n• Powerful actions: chain Set field → Move status, or use Change workflow to escalate breached P1 tickets into High Priority Escalation!",
        ),
      },
      {
        title: w("Mẫu nâng cao: Kết hợp Idle timer + Event rule", "Power pattern: Idle timer + Event rule"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=automation`,
        target: '[data-tour="wf-idle-timers"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "top",
        body: w(
          "Bí quyết xây luồng nhắc nhở & tự đóng phiếu nhiều tầng:\n1. Một Idle timer (⏱) tự nó CHỈ phát ra sự kiện ticket.idle sau N phút làm việc phiếu đứng yên (480m = 1 ngày làm việc; có thể bật Repeat).\n2. Ghép nó với các Event rule nghe ticket.idle và lọc theo data.occurrence:\n   • Lần 1 (data.occurrence eq 1): tự gửi bình luận nhắc người gửi.\n   • Lần 3 (data.occurrence gte 3): điền Resolution summary rồi tự chuyển sang Resolved!\n3. Xem cột Recent runs bên phải: các lần chạy lỗi (failed) luôn nổi lên đầu để bạn phát hiện và sửa cấu hình ngay.",
          "How to build multi-stage reminders and auto-close flows:\n1. An Idle timer (⏱) by itself ONLY emits ticket.idle after N business minutes untouched (480m = 1 business day; supports Repeat).\n2. Pair it with Event rules listening to ticket.idle using data.occurrence:\n   • 1st fire (data.occurrence eq 1): post a polite reminder comment.\n   • 3rd fire (data.occurrence gte 3): fill Resolution summary and auto-move to Resolved!\n3. Watch Recent runs on the right: failed runs always surface first so misconfigured rules stand out immediately.",
        ),
      },
      {
        title: w("Trường tuỳ chỉnh: Checks & Sự kiện khi đổi giá trị", "Custom fields: types, checks & field events"),
        href: `/admin/settings/workflows/${DEMO_IDS.workflow}?tab=fields`,
        target: '[data-tour="wf-fields"]',
        path: "^/admin/settings/workflows/[^/]+$",
        side: "top",
        body: w(
          "Hỗ trợ 8 kiểu trường (text, textarea, number, date, select, user, checkbox, url — văn bản tự do luôn được che dữ liệu cá nhân trước khi lưu).\n\nMỗi trường có 2 lớp tự động hoá riêng trong hộp thoại Edit:\n• Checks: kiểm tra ngay khi lưu (ví dụ Resolution summary tối thiểu 10 ký tự; ngày phải before_sla; URL hợp lệ).\n• When it changes (Field events — on_change, on_set, on_clear, on_equals): ví dụ khi nhân viên tích \"Needs vendor escalation\" (= true), hệ thống tự nâng độ ưu tiên lên P2 và ghi chú nội bộ!\n\nMọi thay đổi quy trình có hiệu lực ngay khi lưu và ghi lý do vào nhật ký kiểm toán.",
          "Supports 8 field types (text, textarea, number, date, select, user, checkbox, url — free text is automatically PII-masked before storage).\n\nEach field has two built-in layers inside Edit:\n• Checks: validated whenever saved (e.g. Resolution summary min 10 chars, date before_sla, valid URL).\n• When it changes (Field events — on_change, on_set, on_clear, on_equals): e.g. ticking \"Needs vendor escalation\" (= true) automatically raises priority to P2 and adds an internal note!\n\nEvery change goes live on save with a reason logged in the audit trail.",
        ),
      },
    ],
  },

  {
    id: "runbooks",
    title: w("Danh mục runbook", "The runbook catalog"),
    summary: w(
      "Quản trị quy trình định nghĩa thao tác tự động, và cách runbook chạy trên phiếu.",
      "A workflow admin defines automated actions, and how they run on a ticket.",
    ),
    audience: (u) => can(u, P.runbooksManage) || can(u, P.runbooksActivate),
    steps: [
      {
        title: w("Danh mục", "The catalog"),
        href: "/admin/settings/runbooks",
        target: HEADER,
        body: w(
          "Runbook là thao tác tự động trên hệ thống thật (ví dụ mở khoá tài khoản Keycloak hoặc gọi bộ thực thi nội bộ). Trên từng phiếu, runbook luôn cần người duyệt và xác nhận; không có cấu hình nào bỏ qua được.",
          "A runbook is an automated action on a real system (such as unlocking a Keycloak account or invoking an internal executor). On every ticket, it always needs a person to approve and run it; no setting can skip that.",
        ),
      },
      {
        title: w("Thêm hoặc sửa", "Add or change"),
        target: "main button",
        text: "Add runbook",
        when: has(P.runbooksManage),
        body: w(
          "\"Add runbook\" (hoặc \"Edit\" ở một dòng): mã, tiêu đề, bộ thực thi, cấu hình JSON, các trường bắt buộc, đối tượng (chỉ người gửi hay bất kỳ ai) và mức rủi ro.",
          "\"Add runbook\" (or \"Edit\" on a row): code, title, executor, JSON config, required fields, target (the requester only, or anyone) and risk.",
        ),
      },
      {
        title: w("Có hiệu lực ngay", "Live at once"),
        target: TABLE,
        side: "top",
        body: w(
          "Thay đổi có hiệu lực ngay khi lưu; lần chạy đã xếp hàng trước đó không chạy bản cũ. Runbook có sẵn chưa bật thì bấm \"Bật · Activate\".",
          "A change is live as soon as it's saved; a run queued before it won't run the old version. A seeded runbook that isn't on yet needs \"Bật · Activate\".",
        ),
      },
      {
        title: w("Trên phiếu", "On a ticket"),
        body: w(
          "Khi AI đề xuất một runbook, phiếu luôn vào hàng chờ duyệt. Người duyệt kiểm tra dữ liệu AI điền, rồi chạy. Xem hướng dẫn \"Xử lý phiếu được giao\".",
          "When the AI proposes a runbook, the ticket always goes to review. The reviewer checks the data the AI filled in and runs it. See the \"Work an assigned ticket\" guide.",
        ),
      },
    ],
  },

  {
    id: "notifications",
    title: w("Thông báo", "Notifications"),
    summary: w(
      "Chuông, ngôn ngữ và kênh nhận thông báo của bạn; với quản lý: bảng mặc định, nhật ký gửi và webhook.",
      "The bell, your language and channels; for managers: the defaults, the delivery log and webhooks.",
    ),
    audience: () => true,
    steps: [
      {
        title: w("Chuông", "The bell"),
        target: 'aside button[aria-label^="Notifications"]',
        side: "right",
        body: w(
          "Thông báo trong ứng dụng hiện ở đây, chưa đọc có số đếm. Bấm một thông báo để mở mục liên quan.",
          "In-app notices show here, with an unread count. Click one to open what it's about.",
        ),
      },
      {
        title: w("Cài đặt của bạn", "Your settings"),
        href: "/me/notifications",
        target: HEADER,
        body: w(
          "Chọn ngôn ngữ của thông báo, rồi bật hoặc tắt từng sự kiện theo kênh: trong ứng dụng hay email. Thông báo bắt buộc (có ổ khoá) không tắt được.",
          "Choose your notices' language, then turn each event on or off per channel: in-app or email. Required notices (with a lock) can't be turned off.",
        ),
      },
      {
        title: w("Bảng mặc định", "The defaults"),
        href: "/admin/settings/notifications",
        target: HEADER,
        when: has(P.notificationsMatrixRead),
        body: w(
          "Ai nhận sự kiện nào qua kênh nào, cho mọi người. Danh sách sự kiện do code định nghĩa, còn mặc định là dữ liệu quản trị quy trình chỉnh; mỗi lần lưu cần lý do.",
          "Who gets each event on which channel, for everyone. The events are defined in code; the defaults are data workflow admins edit, with a reason for every save.",
        ),
      },
      {
        title: w("Nhật ký gửi", "Delivery log"),
        href: "/admin/settings/deliveries",
        target: HEADER,
        when: has(P.notificationsMatrixRead),
        body: w(
          "Mọi email và webhook đã gửi, kèm kết quả. Gửi lỗi? \"Retry\" từng cái hoặc \"Retry all failed\".",
          "Every email and webhook sent, with its result. Failed? \"Retry\" one or \"Retry all failed\".",
        ),
      },
      {
        title: w("Webhook", "Webhooks"),
        href: "/admin/settings/webhooks",
        target: HEADER,
        when: has(P.notificationsWebhooksManage),
        body: w(
          "Đăng ký nhận sự kiện từ danh mục (phiếu, SLA, sự cố, bảo mật) dưới dạng JSON có chữ ký phiên bản 1, chỉ gửi tới các máy chủ trong danh sách cho phép. Bấm \"New subscription\" để thêm.",
          "Subscribe external systems to catalog events (tickets, SLA, incidents, security) as signed JSON v1 payloads, sent to allow-listed hosts only. Press \"New subscription\" to add one.",
        ),
      },
    ],
  },

  {
    id: "infra",
    title: w("Tài nguyên Cloud", "Cloud resources"),
    summary: w(
      "Theo dõi máy chủ, ổ đĩa, mạng, cảnh báo đang kích hoạt, chỉ số Prometheus và thay đổi trợ lý đề xuất.",
      "Inspect servers, volumes, networks, firing alerts, Prometheus metrics and assistant-proposed changes.",
    ),
    audience: has(P.infraRead),
    steps: [
      {
        title: w("Tổng quan tài nguyên Cloud", "Cloud inventory"),
        href: "/infra",
        target: HEADER,
        body: w(
          "Trang này liệt kê những gì đang chạy trong các dự án Cloud bạn có quyền truy cập, kèm bộ lọc theo dự án ở góc trên bên phải. Chuyển giữa 4 thẻ: Servers, Volumes, Networks và Alerts.",
          "This page lists what runs across the cloud projects you can reach, with a Project filter at the top right. Switch across Servers, Volumes, Networks and Alerts.",
        ),
      },
      {
        title: w("Mở một máy chủ", "Open a server"),
        href: "/infra",
        target: TABLE,
        side: "top",
        body: w(
          "Mỗi dòng hiện trạng thái, dự án, cấu hình (flavor) và địa chỉ IP. Bấm vào tên máy chủ để mở trang chi tiết.",
          "Each row shows status, project, flavor and IP addresses. Click any server name to inspect its full page.",
        ),
      },
      {
        title: w("Trạng thái, ổ đĩa và cảnh báo", "State, volumes & alerts"),
        target: "#state",
        path: "^/infra/servers/[^/]+$",
        demoHref: `/infra/servers/${DEMO_IDS.server}`,
        wait: w(
          "Mở một máy chủ mẫu trong danh sách, hoặc bấm \"Mở mục mẫu\" để đi tiếp.",
          "Open a sample server from the list, or press \"Open sample\" to go on.",
        ),
        side: "right",
        body: w(
          "Cột trái hiện trạng thái hiện tại, host, cấu hình, địa chỉ mạng, security group và metadata. Cột phải liệt kê các ổ đĩa đang gắn (bấm để nhảy thẳng sang trang ổ đĩa) và các cảnh báo đang kích hoạt trên máy chủ này.",
          "The left panel shows live state, host, flavor, addresses, security groups and metadata. On the right are attached volumes (click any to open its page) and alerts currently firing on this server.",
        ),
      },
      {
        title: w("Chỉ số Prometheus, PromQL & thay đổi trợ lý", "Metrics, PromQL & assistant changes"),
        target: "#promql",
        path: "^/infra/servers/[^/]+$",
        demoHref: `/infra/servers/${DEMO_IDS.server}`,
        side: "top",
        body: w(
          "Panel Metrics tự chạy các chỉ số chuẩn (CPU, Memory, Root disk) theo khung giờ 1h / 6h / 24h và cho phép bạn chạy PromQL tự do giới hạn trong dự án của tài nguyên này.\n\nNếu Trợ lý AI đề xuất thay đổi trên tài nguyên này (ví dụ khởi động lại hoặc mở rộng ổ đĩa), thẻ xác nhận sẽ hiện ở trên cùng trang — chỉ thực thi khi người có quyền infra:operate bấm xác nhận.",
          "Metrics runs preset queries (CPU, Memory, Root disk) over 1h / 6h / 24h windows and lets you run custom PromQL scoped to this resource's project.\n\nIf the Assistant proposes a change on this resource (like a reboot or volume resize), its confirmation card appears at the top of the page — nothing runs until someone with infra:operate confirms it.",
        ),
      },
    ],
  },

  {
    id: "access",
    title: w("Nhân sự, phòng ban & phân quyền", "People, departments & access"),
    summary: w(
      "Mời nhân sự, quản lý cây phòng ban, xây vai trò tuỳ chỉnh, tổ chức rà soát quyền và xem quyền của chính bạn.",
      "Invite people, manage the department tree, build custom roles, run access reviews and inspect your own access.",
    ),
    audience: (u) =>
      can(u, P.peopleRead) ||
      can(u, P.departmentsRead) ||
      can(u, P.rolesManage) ||
      can(u, P.reviewManage),
    steps: [
      {
        title: w("Danh sách nhân sự", "People directory"),
        href: "/admin/settings/people",
        target: HEADER,
        when: has(P.peopleRead),
        body: w(
          "Mọi tài khoản trong hệ thống: vai trò cơ sở (Employee, Technician, Manager, Security), phòng ban, nhóm và vai trò bổ sung. Người có quyền có thể mời nhân sự mới, đổi vai trò cơ sở hoặc mở hồ sơ để cấp / thu hồi quyền kèm lý do.",
          "Every account in the system: base role (Employee, Technician, Manager, Security), department, teams and add-on roles. Authorised admins can invite new people, change base roles, or open a person's record to grant or revoke roles with a reason.",
        ),
      },
      {
        title: w("Cây phòng ban & nhập CSV", "Departments & CSV import"),
        href: "/admin/settings/departments",
        target: HEADER,
        when: has(P.departmentsRead),
        body: w(
          "Cấu trúc phòng ban phân cấp, trưởng phòng (department head) và mã trung tâm chi phí (cost centre). Bạn có thể nhập hàng loạt phòng ban/nhân sự bằng CSV, xếp người vào phòng ban, và uỷ quyền các vai trò cho phép uỷ quyền trong phạm vi phòng ban.",
          "The hierarchical org tree, each unit's department head and cost centre. Import units or people via CSV, place members into departments, and delegate delegable roles scoped to a department and its sub-units.",
        ),
      },
      {
        title: w("Vai trò hệ thống & vai trò tuỳ chỉnh", "System & custom roles"),
        href: "/admin/settings/roles",
        target: HEADER,
        when: has(P.rolesManage),
        body: w(
          "Vai trò hệ thống do mã nguồn định nghĩa. Tại đây bạn tạo vai trò tuỳ chỉnh bằng cách chọn các quyền cụ thể theo từng phân hệ, đánh dấu có cho phép trưởng phòng uỷ quyền (delegable) hay không, và thu hồi vai trò khi không còn dùng (tự động chấm dứt mọi lượt cấp).",
          "System roles are defined in code. Here you build custom roles from individual permissions grouped by area, choose whether department heads may delegate them, and retire roles when no longer needed (ending all active grants).",
        ),
      },
      {
        title: w("Chiến dịch rà soát quyền", "Access review campaigns"),
        href: "/admin/settings/access-reviews",
        target: HEADER,
        when: has(P.reviewManage),
        body: w(
          "Mở đợt rà soát định kỳ theo vai trò hoặc phòng ban. Mỗi lượt cấp quyền tự gửi tới quản lý trực tiếp (hoặc trưởng phòng, rồi người dự phòng) — không ai tự duyệt quyền của mình. Khi đóng đợt rà soát, các mục chưa trả lời được gắn cờ hoặc tự thu hồi theo cấu hình.",
          "Open periodic review campaigns filtered by role or department. Each grant goes to the person's line manager (else department head, else fallback reviewer) — nobody reviews their own access. On close, unanswered grants are flagged or automatically revoked.",
        ),
      },
      {
        title: w("Quyền của tôi & Hộp thư rà soát", "My access & review inbox"),
        href: "/me/access",
        target: HEADER,
        body: w(
          "Mọi nhân viên đều có thể mở \"My access\" ở cuối thanh bên để xem toàn bộ quyền hiện có, phạm vi áp dụng và vai trò nào cấp chúng. Nếu bạn được giao rà soát quyền cho người khác, hãy mở \"My access reviews\" để bấm Keep hoặc Revoke.",
          "Every staff member can open \"My access\" at the bottom of the sidebar to see all effective permissions, scopes and sources. If you're assigned grants to review, open \"My access reviews\" to Keep or Revoke them.",
        ),
      },
    ],
  },

  {
    id: "catalog-settings",
    title: w("Danh mục & khách hàng", "Categories & customers"),
    summary: w(
      "Chỉnh mô tả danh mục dùng cho bộ phân loại AI và ánh xạ hạng ưu tiên khách hàng Cloud.",
      "Configure category definitions that guide the AI classifier and map cloud customer priority tiers.",
    ),
    audience: (u) => can(u, P.categoriesRead) || can(u, P.infraCustomersManage),
    steps: [
      {
        title: w("Danh mục phiếu & mô tả cho AI", "Ticket categories & classifier guide"),
        href: "/admin/settings/categories",
        target: HEADER,
        when: has(P.categoriesRead),
        body: w(
          "Mỗi danh mục hiện thứ tự sắp xếp, nhóm sở hữu và đoạn mô tả \"What it covers\". Đoạn mô tả này được gửi trực tiếp cho mô hình phân loại AI — khi quản lý sửa mô tả hoặc bật/tắt \"routed automatically\", thay đổi áp dụng ngay từ phiếu kế tiếp (có lưu phiên bản và lý do).",
          "Each category shows its sort order, owning team, and \"What it covers\" description. That description is fed straight into the AI classifier — when a manager edits it or toggles automatic routing, it takes effect on the very next ticket (with version and audit reason).",
        ),
      },
      {
        title: w("Khách hàng & hạng ưu tiên Cloud", "Customers & cloud priority tiers"),
        href: "/admin/settings/customers",
        target: HEADER,
        when: has(P.infraCustomersManage),
        body: w(
          "Mỗi khách hàng tương ứng một Keystone domain trong Cloud với hạng standard, business hoặc enterprise. Hạng khách hàng có thể nâng mức ưu tiên khởi điểm của phiếu mới (không bao giờ hạ thấp hơn quy tắc và không đổi phiếu đã mở). Các domain chưa gán nằm ở bảng bên dưới để thêm nhanh.",
          "Each customer maps a cloud Keystone domain to a tier (standard, business or enterprise). A customer's tier can raise a new ticket's starting priority floor (it never lowers one, and existing tickets keep theirs). Unclaimed cloud domains appear below for quick setup.",
        ),
      },
    ],
  },
];
