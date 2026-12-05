window.FraudPreferences = (() => {
  const LANGUAGE_KEY = "fraud_language";
  const THEME_KEY = "fraud_theme";
  const vietnamese = Object.freeze({
    "RISK INTELLIGENCE PLATFORM": "NỀN TẢNG TÌNH BÁO RỦI RO",
    "Fraud Copilot | Risk operations": "Fraud Copilot | Vận hành rủi ro",
    "See risk clearly.": "Nhìn rõ rủi ro.",
    "Make confident decisions.": "Ra quyết định tự tin.",
    "Fraud Operations": "Vận hành chống gian lận",
    "Risk operations workspace": "Không gian vận hành rủi ro",
    "RISK INTELLIGENCE": "TÌNH BÁO RỦI RO",
    "Demo: analyst1 / analyst123 · lead1 / lead123 · admin / admin123": "Tài khoản demo: analyst1 / analyst123 · lead1 / lead123 · admin / admin123",
    "Risk Analyst": "Chuyên viên rủi ro",
    "Email": "Email",
    "All statuses": "Tất cả trạng thái",
    "Prometheus": "Prometheus",
    "RUNTIME": "ĐANG CHẠY",
    "DATA": "DỮ LIỆU",
    "FRAUD COPILOT": "FRAUD COPILOT",
    "Case —": "Hồ sơ —",
    "See risk clearly. Make confident decisions.": "Nhìn rõ rủi ro. Ra quyết định tự tin.",
    "Secure analyst workspace": "Không gian làm việc an toàn cho chuyên viên",
    "RISK OPERATIONS PLATFORM": "NỀN TẢNG VẬN HÀNH RỦI RO",
    "Transactions, model signals, and investigation records in one unified workspace.": "Giao dịch, tín hiệu mô hình và hồ sơ điều tra trong cùng một không gian làm việc.",
    "Clear priorities": "Ưu tiên rõ ràng",
    "Focus on cases that need review": "Tập trung vào các hồ sơ cần xem xét",
    "Complete evidence": "Bằng chứng đầy đủ",
    "Trace every relevant signal": "Truy vết mọi tín hiệu liên quan",
    "Transparent decisions": "Quyết định minh bạch",
    "Record every analyst action": "Ghi nhận mọi thao tác của chuyên viên",
    "SECURE ANALYST ACCESS": "TRUY CẬP AN TOÀN DÀNH CHO CHUYÊN VIÊN",
    "Welcome back": "Chào mừng bạn quay lại",
    "Sign in to continue to the risk investigation workspace.": "Đăng nhập để tiếp tục vào không gian điều tra rủi ro.",
    "Username": "Tên đăng nhập",
    "Password": "Mật khẩu",
    "Sign in": "Đăng nhập",
    "Reconnect to your session": "Kết nối lại phiên làm việc",
    "Accounts are provisioned by an administrator. Contact your administrator if you need access.": "Tài khoản do quản trị viên cấp. Hãy liên hệ quản trị viên nếu bạn cần quyền truy cập.",
    "Forgot password?": "Quên mật khẩu?",
    "or": "hoặc",
    "Continue with Google": "Tiếp tục với Google",
    "WORKSPACE": "KHÔNG GIAN LÀM VIỆC",
    "Risk Overview": "Tổng quan rủi ro",
    "Risk Analytics": "Phân tích rủi ro",
    "Review Queue": "Hàng đợi xét duyệt",
    "Decision History": "Lịch sử quyết định",
    "Manual Review": "Xét duyệt thủ công",
    "Audit Log": "Nhật ký kiểm toán",
    "System Monitoring": "Giám sát hệ thống",
    "Account Management": "Quản lý tài khoản",
    "Accounts": "Tài khoản",
    "Login History": "Lịch sử đăng nhập",
    "Fault Injection": "Mô phỏng lỗi",
    "Settings": "Cài đặt",
    "Search case or transaction...": "Tìm hồ sơ hoặc giao dịch...",
    "Search case or transaction": "Tìm hồ sơ hoặc giao dịch",
    "Launching Fraud Copilot": "Đang khởi chạy Fraud Copilot",
    "Target transaction rate per second": "Tốc độ giao dịch mục tiêu mỗi giây",
    "Case status": "Trạng thái hồ sơ",
    "Search actor, event, or entity...": "Tìm người thực hiện, sự kiện hoặc đối tượng...",
    "Scoring active": "Đang chấm điểm",
    "Refresh": "Làm mới",
    "Open account profile": "Mở hồ sơ tài khoản",
    "System status unknown": "Chưa rõ trạng thái hệ thống",
    "Open System Monitoring": "Mở mục Giám sát hệ thống",
    "Log out": "Đăng xuất",
    "LIVE RISK OPERATIONS · FRAUD COPILOT": "VẬN HÀNH RỦI RO TRỰC TIẾP · FRAUD COPILOT",
    "Loading data...": "Đang tải dữ liệu...",
    "Review cases": "Xét duyệt hồ sơ",
    "Transactions Processed": "Giao dịch đã xử lý",
    "— transactions in the last 60 minutes": "— giao dịch trong 60 phút qua",
    "Open High-Risk Cases": "Hồ sơ rủi ro cao đang mở",
    "— new cases in the last 60 minutes": "— hồ sơ mới trong 60 phút qua",
    "Open Medium-Risk Cases": "Hồ sơ rủi ro trung bình đang mở",
    "— unscored transactions": "— giao dịch chưa được chấm điểm",
    "Review Rate": "Tỷ lệ cần xét duyệt",
    "Open high- and medium-risk cases / scored transactions": "Hồ sơ rủi ro cao và trung bình đang mở / giao dịch đã chấm điểm",
    "Analyst Decisions by Risk Level": "Quyết định của chuyên viên theo mức rủi ro",
    "Decision outcomes grouped by model-predicted risk level.": "Kết quả quyết định được nhóm theo mức rủi ro dự đoán của mô hình.",
    "Loading decision data...": "Đang tải dữ liệu quyết định...",
    "Data & Score Drift": "Độ lệch dữ liệu và điểm số",
    "Population Stability Index against the model validation baseline · refreshes every minute.": "Chỉ số ổn định quần thể so với dữ liệu kiểm định mô hình · làm mới mỗi phút.",
    "Loading drift data...": "Đang tải dữ liệu độ lệch...",
    "Flagged Transactions": "Giao dịch được cảnh báo",
    "Cases awaiting review, ordered by fraud probability.": "Hồ sơ đang chờ xét duyệt, sắp xếp theo xác suất gian lận.",
    "View queue →": "Xem hàng đợi →",
    "System Health": "Tình trạng hệ thống",
    "Service availability, model quality, processing queues, and simulator operations.": "Tình trạng dịch vụ, chất lượng mô hình, hàng đợi xử lý và hoạt động mô phỏng.",
    "Live availability of application services and infrastructure.": "Tình trạng khả dụng trực tiếp của các dịch vụ ứng dụng và hạ tầng.",
    "Checking": "Đang kiểm tra",
    "Checking service health...": "Đang kiểm tra tình trạng dịch vụ...",
    "Cases per Second": "Số hồ sơ mỗi giây",
    "Open cases per second by risk level · last 5 minutes.": "Số hồ sơ mở mỗi giây theo mức rủi ro · 5 phút qua.",
    "Waiting for simulator data...": "Đang chờ dữ liệu mô phỏng...",
    "Target": "Mục tiêu",
    "transactions / sec": "giao dịch / giây",
    "New cases (5-sec avg): 0 / sec": "Hồ sơ mới (trung bình 5 giây): 0 / giây",
    "Run Simulator": "Chạy mô phỏng",
    "Delete simulator-generated data and replay from the beginning": "Xóa dữ liệu do mô phỏng tạo và chạy lại từ đầu",
    "Reset & replay": "Đặt lại và chạy lại",
    "Model Service Latency & Throughput": "Độ trễ và thông lượng dịch vụ mô hình",
    "P95 inference latency and requests per second over the last 60 minutes.": "Độ trễ suy luận P95 và số yêu cầu mỗi giây trong 60 phút qua.",
    "P95 Latency · 60 min": "Độ trễ P95 · 60 phút",
    "Core processing target: ≤ 500 ms": "Mục tiêu xử lý cốt lõi: ≤ 500 ms",
    "Loading model metrics...": "Đang tải chỉ số mô hình...",
    "Online Detection · Delayed Labels": "Phát hiện trực tuyến · Nhãn đến trễ",
    "Medium + High routing checked against ground-truth labels · refreshes every minute.": "Đối chiếu luồng rủi ro trung bình và cao với nhãn thực tế · làm mới mỗi phút.",
    "Release the oldest scored transactions that still need labels": "Gán nhãn cho các giao dịch đã chấm điểm lâu nhất còn thiếu nhãn",
    "Send labels · 100 oldest frauds": "Gửi nhãn · 100 giao dịch gian lận cũ nhất",
    "LAST 24 HOURS": "24 GIỜ QUA",
    "Pipeline Overview": "Tổng quan quy trình",
    "Model signals, input quality, and queues that need attention.": "Tín hiệu mô hình, chất lượng dữ liệu đầu vào và hàng đợi cần chú ý.",
    "Live": "Trực tiếp",
    "Model Signals": "Tín hiệu mô hình",
    "Most frequent explanation factors": "Các yếu tố giải thích phổ biến nhất",
    "Loading model signals...": "Đang tải tín hiệu mô hình...",
    "Input Validation": "Kiểm tra dữ liệu đầu vào",
    "Most common validation issues": "Các lỗi kiểm tra phổ biến nhất",
    "Loading validation data...": "Đang tải dữ liệu kiểm tra...",
    "Queue Health": "Tình trạng hàng đợi",
    "Unscored transactions and dead-letter jobs": "Giao dịch chưa chấm điểm và tác vụ lỗi không thể xử lý",
    "Loading queue status...": "Đang tải trạng thái hàng đợi...",
    "Processing Queues": "Hàng đợi xử lý",
    "Current waiting jobs by worker.": "Các tác vụ đang chờ theo từng worker.",
    "Scoring": "Chấm điểm",
    "Brief generation": "Tạo bản tóm tắt",
    "Case events": "Sự kiện hồ sơ",
    "Create user accounts, assign roles, and lock or unlock access.": "Tạo tài khoản, phân quyền và khóa hoặc mở quyền truy cập.",
    "Display name": "Tên hiển thị",
    "Email (optional)": "Email (không bắt buộc)",
    "Role": "Vai trò",
    "Analyst": "Chuyên viên",
    "Risk Lead": "Trưởng nhóm rủi ro",
    "Admin": "Quản trị viên",
    "Initial password": "Mật khẩu ban đầu",
    "Share the initial password with the user through a secure channel.": "Gửi mật khẩu ban đầu cho người dùng qua kênh an toàn.",
    "Create account": "Tạo tài khoản",
    "Search username, name, or email...": "Tìm tên đăng nhập, họ tên hoặc email...",
    "Name": "Họ tên",
    "Status": "Trạng thái",
    "Created": "Ngày tạo",
    "Action": "Thao tác",
    "Successful and failed password sign-ins, without recording IP addresses or user agents.": "Các lần đăng nhập bằng mật khẩu thành công và thất bại; không lưu địa chỉ IP hoặc thông tin trình duyệt.",
    "Filter by username...": "Lọc theo tên đăng nhập...",
    "Result": "Kết quả",
    "Time": "Thời gian",
    "Recorded case and administrative actions.": "Các thao tác quản trị và xử lý hồ sơ đã được ghi nhận.",
    "Actor": "Người thực hiện",
    "Event": "Sự kiện",
    "Entity": "Đối tượng",
    "Details": "Chi tiết",
    "Inspect transactions that could not be scored and create a review case.": "Kiểm tra các giao dịch không thể chấm điểm và tạo hồ sơ xét duyệt.",
    "Loading transactions...": "Đang tải giao dịch...",
    "Simulate data, ML, and LLM failures to test retry and fallback behavior.": "Mô phỏng lỗi dữ liệu, ML và LLM để kiểm tra cơ chế thử lại và dự phòng.",
    "Service failures": "Lỗi dịch vụ",
    "Applies to new jobs; runtime settings are shared across the local stack.": "Áp dụng cho tác vụ mới; cấu hình chạy được dùng chung trong hệ thống cục bộ.",
    "ML inference": "Suy luận ML",
    "Failure rate (%)": "Tỷ lệ lỗi (%)",
    "Additional latency (ms)": "Độ trễ bổ sung (ms)",
    "LLM / API": "LLM / API",
    "Simulated failure rate (%)": "Tỷ lệ lỗi mô phỏng (%)",
    "ML failures are retried, then routed to Manual Review. LLM failures are retried, then use a rule-based brief. Failed transactions are never downgraded to LOW.": "Lỗi ML sẽ được thử lại rồi chuyển sang Xét duyệt thủ công. Lỗi LLM sẽ được thử lại rồi dùng bản tóm tắt theo quy tắc. Giao dịch lỗi không bao giờ bị hạ xuống mức THẤP.",
    "Apply": "Áp dụng",
    "Reset to defaults": "Khôi phục mặc định",
    "Invalid transaction data": "Dữ liệu giao dịch không hợp lệ",
    "Send a malformed transaction to test validation and manual fallback.": "Gửi giao dịch sai định dạng để kiểm tra xác thực và phương án dự phòng thủ công.",
    "Fault type": "Loại lỗi",
    "Missing required field": "Thiếu trường bắt buộc",
    "Incorrect data type": "Sai kiểu dữ liệu",
    "Invalid value": "Giá trị không hợp lệ",
    "Custom JSON payload": "Dữ liệu JSON tùy chỉnh",
    "Field to omit": "Trường cần bỏ",
    "Field with incorrect type": "Trường có kiểu dữ liệu sai",
    "Invalid value to send": "Giá trị không hợp lệ cần gửi",
    "Negative amt (-100)": "Số tiền âm (-100)",
    "Out-of-range lat (999)": "Vĩ độ ngoài phạm vi (999)",
    "Out-of-range long (999)": "Kinh độ ngoài phạm vi (999)",
    "Transaction payload (JSON)": "Dữ liệu giao dịch (JSON)",
    "Request payload preview": "Xem trước dữ liệu yêu cầu",
    "Send test transaction": "Gửi giao dịch kiểm thử",
    "Open review cases": "Hồ sơ đang chờ xét duyệt",
    "Human review workload": "Khối lượng xét duyệt thủ công",
    "High priority": "Ưu tiên cao",
    "Needs attention": "Cần chú ý",
    "Medium priority": "Ưu tiên trung bình",
    "Needs review": "Cần xét duyệt",
    "Priority cases": "Hồ sơ ưu tiên",
    "Cases are sorted by model confidence.": "Hồ sơ được sắp xếp theo độ tin cậy của mô hình.",
    "Export view": "Xuất danh sách",
    "Search case ID or transaction...": "Tìm mã hồ sơ hoặc giao dịch...",
    "Search cases": "Tìm hồ sơ",
    "Priority": "Mức ưu tiên",
    "All priorities": "Tất cả mức ưu tiên",
    "High": "Cao",
    "Medium": "Trung bình",
    "Low": "Thấp",
    "Fraud probability": "Xác suất gian lận",
    "All probabilities": "Tất cả mức xác suất",
    "Workflow": "Quy trình",
    "All workflows": "Tất cả quy trình",
    "Open": "Đang mở",
    "In review": "Đang xét duyệt",
    "Escalated": "Đã chuyển cấp",
    "Needs more info": "Cần thêm thông tin",
    "Returned": "Đã trả lại",
    "Confirmed fraud": "Xác nhận gian lận",
    "Confirmed (demo)": "Đã xác nhận (mô phỏng)",
    "Closed": "Đã đóng",
    "Received from": "Nhận từ ngày",
    "Received to": "Nhận đến ngày",
    "Evidence": "Bằng chứng",
    "All evidence": "Tất cả bằng chứng",
    "No brief": "Chưa có bản tóm tắt",
    "Pending": "Đang chờ",
    "Running": "Đang chạy",
    "Ready": "Sẵn sàng",
    "Failed": "Thất bại",
    "Failed (timeout)": "Thất bại (quá thời gian)",
    "Sort by": "Sắp xếp theo",
    "Newest received": "Mới nhận gần đây",
    "Oldest received": "Nhận lâu nhất",
    "Highest probability": "Xác suất cao nhất",
    "Lowest probability": "Xác suất thấp nhất",
    "Clear filters": "Xóa bộ lọc",
    "Case / transaction": "Hồ sơ / giao dịch",
    "Received": "Thời điểm nhận",
    "Loading cases": "Đang tải hồ sơ",
    "Export decisions": "Xuất quyết định",
    "Search case, transaction, merchant, reviewer...": "Tìm hồ sơ, giao dịch, đơn vị bán hoặc người xét duyệt...",
    "Filter analyst decisions": "Lọc quyết định của chuyên viên",
    "All decisions": "Tất cả quyết định",
    "Dismissed / safe": "Đã loại bỏ / an toàn",
    "Insufficient evidence": "Không đủ bằng chứng",
    "Scoring stream": "Luồng chấm điểm",
    "All streams": "Tất cả luồng",
    "Scored": "Đã chấm điểm",
    "Unscored": "Chưa chấm điểm",
    "Merchant type": "Loại đơn vị bán",
    "All merchant types": "Tất cả loại đơn vị bán",
    "Entertainment": "Giải trí",
    "Food & dining": "Ăn uống",
    "Gas & transport": "Nhiên liệu và vận tải",
    "Grocery (online)": "Thực phẩm (trực tuyến)",
    "Grocery (in-person)": "Thực phẩm (trực tiếp)",
    "Health & fitness": "Sức khỏe và thể hình",
    "Home": "Nhà cửa",
    "Kids & pets": "Trẻ em và thú cưng",
    "Miscellaneous (online)": "Khác (trực tuyến)",
    "Miscellaneous (in-person)": "Khác (trực tiếp)",
    "Personal care": "Chăm sóc cá nhân",
    "Shopping (online)": "Mua sắm (trực tuyến)",
    "Shopping (in-person)": "Mua sắm (trực tiếp)",
    "Travel": "Du lịch",
    "Fraud score": "Điểm gian lận",
    "All scores": "Tất cả điểm số",
    "Sort order": "Thứ tự sắp xếp",
    "Newest": "Mới nhất",
    "Oldest": "Cũ nhất",
    "Highest score": "Điểm cao nhất",
    "Lowest score": "Điểm thấp nhất",
    "Loading decisions": "Đang tải quyết định",
    "Analyst Decision History": "Lịch sử quyết định của chuyên viên",
    "Recorded case decisions and escalations, with reviewer and decision time.": "Các quyết định và lần chuyển cấp đã ghi nhận, kèm người xét duyệt và thời điểm quyết định.",
    "Merchant": "Đơn vị bán",
    "Model risk": "Rủi ro theo mô hình",
    "Analyst decision": "Quyết định của chuyên viên",
    "Reviewer": "Người xét duyệt",
    "Amount": "Số tiền",
    "Decision time": "Thời điểm quyết định",
    "Analyst Decision Summary": "Tóm tắt quyết định của chuyên viên",
    "Latest recorded decision for each reviewed case.": "Quyết định mới nhất được ghi nhận cho từng hồ sơ đã xét duyệt.",
    "Confirm fraud": "Xác nhận gian lận",
    "Dismiss / safe": "Loại bỏ / an toàn",
    "Escalate to Risk Lead": "Chuyển cho trưởng nhóm rủi ro",
    "Need more info": "Cần thêm thông tin",
    "PREFERENCES": "TÙY CHỌN",
    "Choose how Fraud Copilot looks and which language it uses.": "Tùy chỉnh giao diện và ngôn ngữ của Fraud Copilot.",
    "Changes are saved automatically in this browser.": "Thay đổi được tự động lưu trên trình duyệt này.",
    "Display language": "Ngôn ngữ hiển thị",
    "Appearance": "Giao diện",
    "Light": "Sáng",
    "Dark": "Tối",
    "Close settings": "Đóng cài đặt",
    "RISK OPERATIONS PROFILE": "HỒ SƠ VẬN HÀNH RỦI RO",
    "Analyst Profile": "Hồ sơ chuyên viên",
    "Cases reviewed": "Hồ sơ đã xét duyệt",
    "Current active streak": "Chuỗi ngày hoạt động hiện tại",
    "Total active days": "Tổng số ngày hoạt động",
    "MILESTONES": "CỘT MỐC",
    "Badges": "Huy hiệu",
    "Earned through completed cases": "Nhận được khi hoàn tất hồ sơ",
    "Loading profile...": "Đang tải hồ sơ...",
    "Loading accounts...": "Đang tải tài khoản...",
    "Loading audit log...": "Đang tải nhật ký kiểm toán...",
    "Loading label data...": "Đang tải dữ liệu nhãn...",
    "Loading login history...": "Đang tải lịch sử đăng nhập...",
    "Close profile": "Đóng hồ sơ",
    "CASE REVIEW": "XÉT DUYỆT HỒ SƠ",
    "Review the evidence and record your decision": "Xem bằng chứng và ghi nhận quyết định",
    "Back to queue": "Quay lại hàng đợi",
    "Escalated to Risk Lead": "Đã chuyển cho trưởng nhóm rủi ro",
    "Confirmed as safe": "Xác nhận an toàn",
    "No data": "Không có dữ liệu",
    "Not available": "Không có sẵn",
    "Not recorded": "Chưa được ghi nhận",
    "Not generated": "Chưa được tạo",
    "Not eligible": "Không đủ điều kiện",
    "Original value unavailable": "Không có giá trị gốc",
    "Invalid hour": "Giờ không hợp lệ",
    "No previous transaction": "Không có giao dịch trước đó",
    "Yes": "Có",
    "No": "Không",
    "Transaction overview": "Tổng quan giao dịch",
    "Risk level unavailable": "Không có mức rủi ro",
    "Status unavailable": "Không có trạng thái",
    "Merchant unavailable": "Không có thông tin đơn vị bán",
    "Category unavailable": "Không có danh mục",
    "This is decision support, not a final fraud determination.": "Đây là thông tin hỗ trợ quyết định, không phải kết luận gian lận cuối cùng.",
    "Transaction ID": "Mã giao dịch",
    "Copy full transaction ID": "Sao chép toàn bộ mã giao dịch",
    "Copy": "Sao chép",
    "Factors increasing risk score": "Yếu tố làm tăng điểm rủi ro",
    "Factors decreasing risk score": "Yếu tố làm giảm điểm rủi ro",
    "Factors with no score impact": "Yếu tố không ảnh hưởng đến điểm",
    "Model explanation": "Giải thích của mô hình",
    "No explanation signals available.": "Không có tín hiệu giải thích.",
    "Share of model evidence: this factor's part of everything that moved this transaction's score. \"Without it\" is the approximate fraud probability if this factor were neutral; factors interact, so these do not add up exactly.": "Tỷ trọng bằng chứng mô hình: mức đóng góp của yếu tố này vào điểm giao dịch. “Nếu không có yếu tố này” là xác suất gian lận ước tính khi yếu tố trung tính; các yếu tố tương tác nên tổng tỷ trọng có thể không chính xác tuyệt đối.",
    "Relative impact among the returned signals; contributions are not percentages.": "Mức ảnh hưởng tương đối giữa các tín hiệu trả về; giá trị đóng góp không phải phần trăm.",
    "No change": "Không thay đổi",
    "Highest impact": "Ảnh hưởng lớn nhất",
    "Lower impact": "Ảnh hưởng thấp hơn",
    "of model evidence": "trong bằng chứng mô hình",
    "Without it:": "Nếu không có yếu tố này:",
    "Model details": "Chi tiết mô hình",
    "Feature": "Đặc trưng",
    "Contribution (log-odds)": "Mức đóng góp (log-odds)",
    "Share": "Tỷ trọng",
    "Raw model score": "Điểm số mô hình gốc",
    "Model version": "Phiên bản mô hình",
    "Threshold config": "Cấu hình ngưỡng",
    "Input data version": "Phiên bản dữ liệu đầu vào",
    "Brief status": "Trạng thái bản tóm tắt",
    "Brief model / prompt": "Mô hình / prompt tạo tóm tắt",
    "Playbook version": "Phiên bản sổ tay quy trình",
    "Transaction amount": "Số tiền giao dịch",
    "Transaction hour": "Giờ giao dịch",
    "Average amount (previous 7 days)": "Số tiền trung bình (7 ngày trước)",
    "Average amount (previous 24 hours)": "Số tiền trung bình (24 giờ trước)",
    "Total amount (previous 24 hours)": "Tổng số tiền (24 giờ trước)",
    "Maximum amount (previous 7 days)": "Số tiền lớn nhất (7 ngày trước)",
    "Amount variability (previous 7 days)": "Mức biến động số tiền (7 ngày trước)",
    "Transactions in the previous hour": "Số giao dịch trong giờ trước",
    "Transactions in the previous 24 hours": "Số giao dịch trong 24 giờ trước",
    "Transactions in the previous 7 days": "Số giao dịch trong 7 ngày trước",
    "Amount-to-average ratio (7 days)": "Tỷ lệ số tiền so với trung bình (7 ngày)",
    "Amount-to-maximum ratio (7 days)": "Tỷ lệ số tiền so với mức cao nhất (7 ngày)",
    "Amount-to-average ratio (24 hours)": "Tỷ lệ số tiền so với trung bình (24 giờ)",
    "Home-to-merchant distance": "Khoảng cách từ nhà đến nơi mua hàng",
    "Time since previous transaction": "Thời gian từ giao dịch trước",
    "Customer age": "Tuổi khách hàng",
    "Previous transaction amount": "Số tiền giao dịch trước",
    "Amount vs. previous transaction": "Số tiền so với giao dịch trước",
    "Time since the second-to-last transaction": "Thời gian từ giao dịch trước đó nữa",
    "Distance from previous merchant": "Khoảng cách từ nơi mua hàng trước",
    "Travel speed from previous merchant": "Tốc độ di chuyển từ nơi mua hàng trước",
    "City population": "Dân số thành phố",
    "Day of week": "Ngày trong tuần",
    "Transaction month": "Tháng giao dịch",
    "Transaction day": "Ngày giao dịch",
    "Weekend transaction": "Giao dịch cuối tuần",
    "No cases match these filters.": "Không có hồ sơ phù hợp với bộ lọc.",
    "Could not load cases:": "Không thể tải hồ sơ:",
    "Could not load manual decisions:": "Không thể tải quyết định thủ công:",
    "Please sign in to continue.": "Vui lòng đăng nhập để tiếp tục.",
    "The session changed. Please retry.": "Phiên làm việc đã thay đổi. Vui lòng thử lại.",
    "Your session has expired. Please sign in again.": "Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.",
    "Request failed": "Yêu cầu thất bại",
    "Could not load Fault Lab configuration:": "Không thể tải cấu hình Mô phỏng lỗi:",
    "Useful": "Hữu ích",
    "Not useful": "Không hữu ích",
    "Saved as Useful.": "Đã lưu là Hữu ích.",
    "Saved as Not useful.": "Đã lưu là Không hữu ích.",
    "Edit feedback": "Sửa phản hồi",
    "Save feedback": "Lưu phản hồi",
    "Cancel": "Hủy",
    "Why was this brief useful or not useful?": "Vì sao bản tóm tắt này hữu ích hoặc chưa hữu ích?",
    "Supporting case facts": "Thông tin hỗ trợ từ hồ sơ",
    "Analyst insight": "Nhận định dành cho chuyên viên",
    "Analyst insights": "Các nhận định dành cho chuyên viên",
    "Why it matters": "Ý nghĩa",
    "What to verify": "Thông tin cần xác minh",
    "Insight evidence": "Bằng chứng cho nhận định",
    "References": "Tài liệu tham khảo",
    "Review evidence": "Xem xét bằng chứng",
    "No case brief available.": "Không có bản tóm tắt hồ sơ.",
    "Rule-based fallback": "Dự phòng theo quy tắc",
    "Was this brief useful?": "Bản tóm tắt này có hữu ích không?",
    "Feedback note": "Ghi chú phản hồi",
    "(optional)": "(không bắt buộc)",
    "Decisions by predicted risk level": "Quyết định theo mức rủi ro dự đoán",
    "decisions": "quyết định",
    "occurrences": "lần xuất hiện",
    "No model signals to summarize in the last 24 hours.": "Không có tín hiệu mô hình để tổng hợp trong 24 giờ qua.",
    "No input validation issues in the last 24 hours.": "Không có lỗi kiểm tra dữ liệu đầu vào trong 24 giờ qua.",
    "Unscored · last 24h": "Chưa chấm điểm · 24 giờ qua",
    "No simulator data is available yet.": "Chưa có dữ liệu mô phỏng.",
    "Cases / sec": "Hồ sơ / giây",
    "cases per second": "hồ sơ mỗi giây",
    "Interactive total cases per second chart over the last 5 minutes": "Biểu đồ tương tác tổng số hồ sơ mỗi giây trong 5 phút qua",
    "cases / sec": "hồ sơ / giây",
    "Now": "Hiện tại",
    "Unable to load model metrics:": "Không thể tải chỉ số mô hình:",
    "No scored transactions yet. Drift is reported once at least": "Chưa có giao dịch được chấm điểm. Độ lệch sẽ được báo cáo khi có ít nhất",
    "transactions are scored.": "giao dịch được chấm điểm.",
    "Score distribution (PSI)": "Phân phối điểm số (PSI)",
    "Review rate · expected → live": "Tỷ lệ xét duyệt · dự kiến → hiện tại",
    "Medium + High share of scored traffic": "Tỷ trọng giao dịch rủi ro trung bình và cao đã chấm điểm",
    "Unscored inputs": "Dữ liệu đầu vào chưa chấm điểm",
    "recent transactions": "giao dịch gần đây",
    "Window": "Khoảng thời gian",
    "scored rows · model": "bản ghi đã chấm điểm · mô hình",
    "No monitored features.": "Không có đặc trưng được giám sát.",
    "No ground-truth labels yet ·": "Chưa có nhãn thực tế ·",
    "scored transactions are waiting for theirs. Press “Send labels” to release the labels of the oldest ones, or run the CLI simulator with --label-delay-s.": "giao dịch đã chấm điểm đang chờ nhãn. Nhấn “Gửi nhãn” để gán nhãn cho các giao dịch cũ nhất hoặc chạy trình mô phỏng CLI với --label-delay-s.",
    "Recall · Medium + High": "Độ bao phủ · rủi ro trung bình và cao",
    "of": "trên",
    "labelled frauds sent to review · target": "giao dịch gian lận đã gán nhãn được chuyển xét duyệt · mục tiêu",
    "Precision · Medium + High": "Độ chính xác · rủi ro trung bình và cao",
    "false alerts · review rate": "cảnh báo nhầm · tỷ lệ xét duyệt",
    "Missed frauds (routed Low)": "Gian lận bị bỏ sót (xếp mức thấp)",
    "High-risk recall": "Độ bao phủ rủi ro cao",
    "unscored frauds sent to manual review": "giao dịch gian lận chưa chấm điểm được chuyển sang xét duyệt thủ công",
    "Labels arrived": "Nhãn đã nhận",
    "labelled": "đã gán nhãn",
    "pending": "đang chờ",
    "lag p50": "độ trễ p50",
    "There are no cases awaiting review.": "Không có hồ sơ nào đang chờ xét duyệt.",
    "No service health data is available.": "Không có dữ liệu tình trạng dịch vụ.",
    "Service health could not be loaded:": "Không thể tải tình trạng dịch vụ:",
    "Pipeline monitoring unavailable:": "Không thể tải thông tin giám sát quy trình:",
    "Unable to load overview data:": "Không thể tải dữ liệu tổng quan:",
    "calibrated probability": "xác suất đã hiệu chỉnh",
    "No manually classified transactions found.": "Không tìm thấy giao dịch đã được phân loại thủ công.",
    "This case is closed": "Hồ sơ này đã đóng",
    "Edit": "Chỉnh sửa",
    "No accounts found.": "Không tìm thấy tài khoản.",
    "Could not load accounts:": "Không thể tải tài khoản:",
    "No sign-in events found.": "Không tìm thấy sự kiện đăng nhập.",
    "Could not load login history:": "Không thể tải lịch sử đăng nhập:",
    "No audit events found.": "Không tìm thấy sự kiện kiểm toán.",
    "Could not load audit log:": "Không thể tải nhật ký kiểm toán:",
    "No test transaction submitted yet.": "Chưa gửi giao dịch kiểm thử nào.",
    "Validation errors": "Lỗi xác thực",
    "This transaction was routed to Manual Review.": "Giao dịch này đã được chuyển sang Xét duyệt thủ công.",
    "Open Manual Review": "Mở mục Xét duyệt thủ công",
    "Data": "Dữ liệu",
    "No validation details were recorded.": "Không có thông tin xác thực nào được ghi nhận.",
    "Trace": "Mã truy vết",
    "Transaction data": "Dữ liệu giao dịch",
    "Select a risk level": "Chọn mức rủi ro",
    "Create review case": "Tạo hồ sơ xét duyệt",
    "No transactions are waiting for manual review.": "Không có giao dịch nào đang chờ xét duyệt thủ công.",
    "Could not load manual review queue:": "Không thể tải hàng đợi xét duyệt thủ công:",
    "This case already has a final outcome.": "Hồ sơ này đã có kết quả cuối cùng.",
    "Revising this decision appends a new entry to the audit history.": "Thay đổi quyết định sẽ thêm một mục mới vào lịch sử kiểm toán.",
    "Review note": "Ghi chú xét duyệt",
    "Add investigation notes or handoff context...": "Thêm ghi chú điều tra hoặc thông tin bàn giao...",
    "Investigation checklist": "Danh sách kiểm tra điều tra",
    "Transaction details": "Chi tiết giao dịch",
    "Record the review outcome or send this case to a Risk Lead. Decisions are audited in case history; no payment or account blocking integration is connected.": "Ghi nhận kết quả xét duyệt hoặc chuyển hồ sơ cho trưởng nhóm rủi ro. Các quyết định được lưu trong lịch sử hồ sơ; hệ thống không kết nối chức năng thanh toán hoặc khóa tài khoản.",
    "Decision history": "Lịch sử quyết định",
    "In Review": "Đang xét duyệt",
    "Needs More Info": "Cần thêm thông tin",
    "Confirmed Simulated": "Đã xác nhận mô phỏng",
    "Open cases": "Hồ sơ đang mở",
    "Could not load profile:": "Không thể tải hồ sơ:",
    "Missing value": "Thiếu giá trị",
    "Out of range": "Ngoài phạm vi",
    "Invalid format": "Sai định dạng",
    "Average impact ·": "Mức ảnh hưởng trung bình ·",
    "Case updates": "Cập nhật hồ sơ",
    "jobs need attention": "tác vụ cần chú ý",
    "Queues clear": "Hàng đợi hoạt động bình thường",
    "Low risk": "Rủi ro thấp",
    "Medium risk": "Rủi ro trung bình",
    "High risk": "Rủi ro cao",
    "High Risk": "Rủi ro cao",
    "Medium Risk": "Rủi ro trung bình",
    "Low Risk": "Rủi ro thấp",
    "Open medium-risk cases awaiting review": "Hồ sơ rủi ro trung bình đang chờ xét duyệt",
    "Dismissed as safe": "Đã loại bỏ, xác nhận an toàn",
    "More information needed": "Cần thêm thông tin",
    "Stable": "Ổn định",
    "Moderate drift": "Độ lệch trung bình",
    "Significant drift": "Độ lệch đáng kể",
    "Not enough data": "Không đủ dữ liệu",
    "On target": "Đạt mục tiêu",
    "Recall below target": "Độ bao phủ thấp hơn mục tiêu",
    "Not enough labels": "Không đủ nhãn",
    "Unknown amount": "Không rõ số tiền",
    "Unknown merchant": "Không rõ đơn vị bán",
    "Unknown": "Không rõ",
    "Operational": "Đang hoạt động",
    "Degraded": "Hoạt động không ổn định",
    "Unavailable": "Không khả dụng",
    "All systems operational": "Tất cả hệ thống hoạt động bình thường",
    "Service issues detected": "Phát hiện sự cố dịch vụ",
    "Services unavailable": "Dịch vụ không khả dụng",
    "Status unknown": "Chưa rõ trạng thái",
    "Instances": "Phiên bản",
    "Average Spend · 7 days": "Chi tiêu trung bình · 7 ngày",
    "Spend Total · 24h": "Tổng chi tiêu · 24 giờ",
    "Transaction Count · 24h": "Số giao dịch · 24 giờ",
    "Transaction Count · 7 days": "Số giao dịch · 7 ngày",
    "Distance to Merchant": "Khoảng cách đến nơi mua hàng",
    "Transaction Category": "Danh mục giao dịch",
    "Average impact": "Mức ảnh hưởng trung bình",
    "Current account": "Tài khoản hiện tại",
    "Lock": "Khóa",
    "Unlock": "Mở khóa",
    "Active": "Đang hoạt động",
    "Locked": "Đã khóa",
    "Successful": "Thành công",
    "Account created": "Đã tạo tài khoản",
    "Account unlocked": "Đã mở khóa tài khoản",
    "Account locked": "Đã khóa tài khoản",
    "Unlock this account?": "Mở khóa tài khoản này?",
    "Lock this account and revoke its active sessions?": "Khóa tài khoản này và thu hồi các phiên đang hoạt động?",
    "Save note": "Lưu ghi chú",
    "Service": "Dịch vụ",
    "User": "Người dùng",
    "Case": "Hồ sơ",
    "Show details": "Xem chi tiết",
    "Copy transaction ID": "Sao chép mã giao dịch",
    "Risk level": "Mức rủi ro",
    "Review reason": "Lý do xét duyệt",
    "Explain your assessment": "Giải thích đánh giá của bạn",
    "Drift monitoring unavailable": "Không thể tải dữ liệu giám sát độ lệch",
    "Label monitoring unavailable": "Không thể tải dữ liệu giám sát nhãn",
    "Updated": "Đã cập nhật",
    "Largest change:": "Thay đổi lớn nhất:",
    "missing": "thiếu",
    "validation details": "chi tiết xác thực",
    "Reviewed": "Đã xét duyệt",
    "manually reviewed": "được xét duyệt thủ công",
    "Saving feedback…": "Đang lưu phản hồi…",
    "Updating...": "Đang cập nhật...",
    "Earned": "Đã đạt",
    "In progress": "Đang thực hiện",
    "No scored simulator transactions are waiting for a label. Run the simulator first.": "Không có giao dịch mô phỏng đã chấm điểm nào đang chờ nhãn. Hãy chạy mô phỏng trước.",
    "No scored transactions are waiting for a label.": "Không có giao dịch đã chấm điểm nào đang chờ nhãn.",
    "account locked": "đã khóa tài khoản"
  });

  const textSources = new WeakMap();
  const attributeSources = new WeakMap();
  const ignoredTextTags = new Set(["SCRIPT", "STYLE", "TEXTAREA", "PRE", "CODE"]);
  const translatableAttributes = ["placeholder", "title", "aria-label", "alt"];
  const supportedLanguages = new Set(["en", "vi"]);
  const supportedThemes = new Set(["light", "dark"]);
  let currentLanguage = "en";

  function translateText(value, language) {
    const text = String(value);
    if (language !== "vi") return text;
    const trimmed = text.trim();
    let translated = vietnamese[trimmed];
    if (!translated) {
      const recentTransactions = trimmed.match(/^No scored transactions yet\. Drift is reported once at least ([\d,]+) transactions are scored\.$/);
      const updatedAt = trimmed.match(/^Updated at (.+) · Refreshes every 10 seconds$/);
      const checkedAt = trimmed.match(/^Checked at (.+)$/);
      const labelWait = trimmed.match(/^No ground-truth labels yet · ([\d,]+) scored transactions are waiting for theirs\. Press “Send labels” to release the labels of the oldest ones, or run the CLI simulator with --label-delay-s\.$/);
      const newCaseRate = trimmed.match(/^New cases \(5-sec avg\): ([\d,.]+) \/ sec$/);
      const receivedTrace = trimmed.match(/^Received (.+) · Trace (.+)$/);
      const reviewedCount = trimmed.match(/^([\d,]+)-([\d,]+) \/ ([\d,]+) manually reviewed$/);
      const transactionCountRange = trimmed.match(/^([\d,]+)-([\d,]+) \/ ([\d,]+) transactions$/);
      const attentionJobs = trimmed.match(/^([\d,]+) jobs need attention$/);
      const averageImpact = trimmed.match(/^Average impact · (.+)$/);
      const updateTime = trimmed.match(/^Updated (.+)$/);
      const caseId = trimmed.match(/^Case #(.+)$/);
      const badgeProgress = trimmed.match(/^([\d,]+) \/ ([\d,]+) cases$/);
      const count = trimmed.match(/^(\d+)-(\d+) \/ (\d+) cases?$/);
      const transactionCount = trimmed.match(/^([\d,]+) transactions in the last 60 minutes$/);
      const caseCount = trimmed.match(/^([\d,]+) new cases in the last 60 minutes$/);
      const casesPerSecond = trimmed.match(/^([\d,]+) cases$/);
      if (recentTransactions) translated = `Chưa có giao dịch được chấm điểm. Độ lệch sẽ được báo cáo khi có ít nhất ${recentTransactions[1]} giao dịch được chấm điểm.`;
      else if (updatedAt) translated = `Cập nhật lúc ${updatedAt[1]} · Làm mới mỗi 10 giây`;
      else if (checkedAt) translated = `Đã kiểm tra lúc ${checkedAt[1]}`;
      else if (labelWait) translated = `Chưa có nhãn thực tế · ${labelWait[1]} giao dịch đã chấm điểm đang chờ nhãn. Nhấn “Gửi nhãn” để gán nhãn cho các giao dịch cũ nhất hoặc chạy trình mô phỏng CLI với --label-delay-s.`;
      else if (newCaseRate) translated = `Hồ sơ mới (trung bình 5 giây): ${newCaseRate[1]} / giây`;
      else if (receivedTrace) translated = `Đã nhận ${receivedTrace[1]} · Mã truy vết ${receivedTrace[2]}`;
      else if (reviewedCount) translated = `${reviewedCount[1]}–${reviewedCount[2]} / ${reviewedCount[3]} hồ sơ đã xét duyệt thủ công`;
      else if (transactionCountRange) translated = `${transactionCountRange[1]}–${transactionCountRange[2]} / ${transactionCountRange[3]} giao dịch`;
      else if (attentionJobs) translated = `${attentionJobs[1]} tác vụ cần chú ý`;
      else if (averageImpact) translated = `Mức ảnh hưởng trung bình · ${averageImpact[1]}`;
      else if (updateTime) translated = `Đã cập nhật ${updateTime[1]}`;
      else if (caseId) translated = `Hồ sơ #${caseId[1]}`;
      else if (badgeProgress) translated = `${badgeProgress[1]} / ${badgeProgress[2]} hồ sơ`;
      else if (/^Could not load .+: .+$/.test(trimmed)) {
        const resource = trimmed.slice("Could not load ".length, trimmed.indexOf(":"));
        translated = `${vietnamese[`Could not load ${resource}:`] || "Không thể tải"} ${trimmed.slice(trimmed.indexOf(":") + 1).trim()}`;
      } else if (count) translated = `${count[1]}–${count[2]} / ${count[3]} hồ sơ`;
      else if (transactionCount) translated = `${transactionCount[1]} giao dịch trong 60 phút qua`;
      else if (caseCount) translated = `${caseCount[1]} hồ sơ mới trong 60 phút qua`;
      else if (casesPerSecond) translated = `${casesPerSecond[1]} hồ sơ`;
      else translated = trimmed;
    }
    return translated === trimmed ? text : text.replace(trimmed, translated);
  }

  function translateNode(node, language) {
    if (node.nodeType === Node.TEXT_NODE) {
      const parent = node.parentElement;
      if (!parent || ignoredTextTags.has(parent.tagName)) return;
      if (!textSources.has(node)) textSources.set(node, node.nodeValue);
      const source = textSources.get(node);
      const next = translateText(source, language);
      if (node.nodeValue !== next) node.nodeValue = next;
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const element = node;
    if (ignoredTextTags.has(element.tagName)) return;
    for (const name of translatableAttributes) {
      if (!element.hasAttribute(name)) continue;
      let sources = attributeSources.get(element);
      if (!sources) {
        sources = new Map();
        attributeSources.set(element, sources);
      }
      if (!sources.has(name)) sources.set(name, element.getAttribute(name));
      const source = sources.get(name);
      const next = translateText(source, language);
      if (element.getAttribute(name) !== next) element.setAttribute(name, next);
    }
    for (const child of element.childNodes) translateNode(child, language);
  }

  function applyLanguage(language) {
    const selected = supportedLanguages.has(language) ? language : "en";
    currentLanguage = selected;
    document.documentElement.lang = selected;
    translateNode(document.documentElement, selected);
    const selector = document.querySelector("#language-setting");
    if (selector) selector.value = selected;
    localStorage.setItem(LANGUAGE_KEY, selected);
    document.dispatchEvent(new CustomEvent("fraud-language-change", { detail: { language: selected } }));
  }

  function applyTheme(theme) {
    const selected = supportedThemes.has(theme) ? theme : "light";
    document.documentElement.dataset.theme = selected;
    document.documentElement.style.colorScheme = selected;
    const selector = document.querySelector("#theme-setting");
    if (selector) selector.value = selected;
    localStorage.setItem(THEME_KEY, selected);
  }

  const initialLanguage = localStorage.getItem(LANGUAGE_KEY) || "en";
  const initialTheme = localStorage.getItem(THEME_KEY) || "light";
  applyLanguage(initialLanguage);
  applyTheme(initialTheme);

  const observer = new MutationObserver((mutations) => {
    const language = document.documentElement.lang;
    for (const mutation of mutations) {
      for (const addedNode of mutation.addedNodes) translateNode(addedNode, language);
    }
  });
  observer.observe(document.body, { childList: true, subtree: true });

  const dialog = document.querySelector("#settings-dialog");
  for (const selector of ["#settings-nav", "#settings-nav-login"]) {
    document.querySelector(selector).addEventListener("click", () => dialog.showModal());
  }
  document.querySelector("#settings-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === event.currentTarget) dialog.close();
  });
  document.querySelector("#language-setting").addEventListener("change", (event) => {
    applyLanguage(event.currentTarget.value);
  });
  document.querySelector("#theme-setting").addEventListener("change", (event) => {
    applyTheme(event.currentTarget.value);
  });

  return Object.freeze({
    applyLanguage,
    applyTheme,
    translateText,
    locale: () => currentLanguage === "vi" ? "vi-VN" : "en-US",
  });
})();
