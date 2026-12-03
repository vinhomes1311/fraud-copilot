# Chạy stack bàn giao với Haiku

Haiku chọn tối đa ba rule khác nhau từ các lựa chọn do ứng dụng giới hạn bằng JSON Schema. Ứng dụng dựng phần giải thích từ dữ liệu của ca, giữ liên kết đến nguồn và lưu `rationale_origin=renderer`. Phần chọn checklist vẫn do Haiku thực hiện.

Brief áp dụng cho case MEDIUM và HIGH. Phần giải thích mô tả ý nghĩa của dữ kiện và gợi ý xác minh theo điều kiện. Dashboard tách từng dữ kiện thành một dòng và làm tròn số thập phân dài khi hiển thị.

Brief mới hiển thị tối đa ba nhận định trong **Analyst insights** khi dữ kiện hỗ trợ. Mỗi nhận định nêu phát hiện, ý nghĩa đối với quyết định và bước xác minh cụ thể, kèm dữ kiện làm căn cứ. Backend tính các nhận định từ evidence đã xác minh cho mọi provider và cả brief dự phòng. Haiku có thể chọn nhận định hiển thị đầu tiên trong cùng request chọn checklist.

Sao chép [.env.example](../../.env.example) thành `.env` nếu chưa có, rồi điền
`LLM_API_KEY`. Cấu hình mẫu chọn Haiku, grounded selection và playbook có sẵn.
Máy chạy Docker mở dashboard tại `http://localhost:8080`. Thành viên trong cùng
mạng dùng `http://<IP-máy-host>:8080` nếu firewall cho phép.

```powershell
docker compose up --build -d
Invoke-RestMethod http://localhost:8080/healthz
docker compose exec -T analyst-api python -m simulator.submission_smoke
```

Tìm mã giao dịch mà lệnh in ra trong Review Queue trên [dashboard](http://localhost:8080). Lệnh gửi
giao dịch qua scoring và đợi brief Haiku. Tạo brief có thể tính phí API. Khi đổi
`.env`, chạy `docker compose up -d llm-worker` để nạp cấu hình mới.

Profile v29 đã tạo 213/213 brief hợp lệ ngay lần đầu trên benchmark tổng hợp với hai luồng đồng thời, với p95 tạo brief 2,81 giây. Hàng đợi thử nghiệm xử lý 30/30 job ở lượt đầu và stack localhost lưu được 3/3 brief ở lượt đầu. Đây là kết quả kiểm tra trước triển khai thử. Tỷ lệ nhận định có căn cứ cần được đánh giá riêng trên nội dung hiển thị.
