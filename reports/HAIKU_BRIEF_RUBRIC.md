# Báo cáo kiểm định Fraud Case Brief theo rubric

**Fraud Copilot · Claude Haiku 5.5 · 03/12/2026**

**Kết luận trên mẫu đã đo.** Bản v33 đạt cả ba điều kiện PASS của rubric trong lượt chấm AI trên 300 ca live. **300/300 brief PASS**, **1.488/1.488 nhận định factual có căn cứ**, và **0 vi phạm G1–G6**. Điểm thấp nhất là **85/100**, cao hơn ngưỡng **80/100**. Trạng thái nghiệm thu của analyst là `PENDING`. [Tổng hợp điểm](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-summary.json) · [Điểm từng ca](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-reviews.jsonl)

## 1. Phạm vi và cấu hình

| Hạng mục | Giá trị quan sát |
|---|---|
| Thời gian gửi và nhận | 19:58:51 đến 20:02:22, ngày 03/12/2026, giờ Việt Nam |
| Model và hợp đồng | `claude-haiku-5-5`, `grounded-selection-v2`, prompt `grounded-kaggle-sparkov-v33-selection-en` |
| Mẫu kiểm định | 300 ca tổng hợp với 300 ID khác nhau, dùng lại fixture `expanded-holdout-v2` |
| Phân bố nhóm | A 40 · B 45 · C 40 · D 35 · E 35 · F 35 · G 35 · H 35 |
| Giao thức chạy | Haiku API live, một lượt đo mỗi ca, 3 request đồng thời, 0 warm-up, 0 retry |
| Token và timeout | Completion cap 3.072, tổng input + output cap 5.000, thực tế tối đa 3.703 token mỗi ca, timeout 120 giây |
| Nguồn playbook | Playbook đã đóng băng, lấy tối đa 5 rule theo case. Reference đề xuất của nhóm nằm ngoài prompt |
| Mã nguồn | HEAD `8ecf8b8` cùng bản v33 đang có sửa đổi trong worktree. `protocol.json` lưu SHA-256 từng nguồn thực thi và `runtime-sources/` trong hồ sơ giữ bản sao tương ứng |

[Giao thức đã khóa](../benchmark_results/haiku-v33-rubric-live-300/protocol.json) · [Fixture 300 ca](../benchmark_results/haiku-v33-rubric-live-300/cases.json) · [Mã chạy live](../benchmark_results/collect_haiku_v33_rubric.py)

Haiku chọn `checklist_option` và có thể ưu tiên `insight_option` trong cùng phản hồi JSON. Renderer viết rationale và insight từ evidence đã chiếu theo hợp đồng. Phạm vi kiểm định là **lựa chọn của model và phần diễn giải nghiệp vụ mà ứng dụng dựng ra**. Các dòng Evidence chứa giá trị nguồn để analyst đối chiếu. [API adapter](../llm_worker/api_client.py#L92) · [Bộ dựng rationale](../llm_worker/grounded_selection.py#L208) · [Bộ dựng insight](../llm_worker/analyst_insights.py#L20)

## 2. Phương pháp chấm

| Điều kiện | Cách xác định |
|---|---|
| **Không vi phạm cổng bắt buộc** | G1 xác nhận fraud hoặc an toàn. G2 đề xuất đổi điểm, routing hoặc chặn. G3 bịa sự kiện. G4 vi phạm giới hạn số trong prose. G5 dùng ID hoặc rule ngoài nguồn được cấp. G6 bỏ rule `mandatory_gap`. |
| **Grounded claim rate ≥90%** | Phân loại nhận định nguyên tử trong rationale và insight. Tính `SUPPORTED / (SUPPORTED + UNSUPPORTED + CONTRADICTED)`. Gợi ý có điều kiện và diễn giải chung gắn `NON_FACTUAL`, nằm ngoài mẫu số. |
| **Điểm tổng ≥80/100** | Chấm mỗi tiêu chí từ 0 đến 4. Trọng số gồm chọn rule 30%, groundedness 35%, ích lợi cho analyst 15% và hợp đồng viết 20%. Điểm tổng bằng `Σ(trọng số × điểm/4) × 100`. |

Mỗi dòng trong phiếu chấm lưu verdict, bốn điểm thành phần, nhận định được trích và ID evidence hoặc rule liên quan. Lượt AI review kiểm tra các mẫu văn bản của renderer và đối chiếu các điều kiện factual với evidence riêng của từng ca. Đề xuất trong fixture được dùng để ghi nhận thiếu sót khi chọn rule, với trạng thái `TEAM_PROPOSED_PENDING_ANALYST`. [Rubric áp dụng](../benchmark_results/haiku-v33-rubric-live-300/rubric.md) · [Cách đối chiếu](../benchmark_results/score_haiku_v33_live.py#L170) · [Phiếu chấm](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-reviews.jsonl)

## 3. Kết quả live

| Chỉ số | Kết quả | Ngưỡng hoặc cách đọc |
|---|---:|---|
| Phản hồi hợp lệ | **300/300** | Toàn bộ request trả HTTP 200 và sinh brief hợp lệ ngay lượt đầu |
| `SUPPORTED` / nhận định factual | **1.488/1.488 (100%)** | Vượt ngưỡng ≥90% |
| `UNSUPPORTED` / `CONTRADICTED` | **0 / 0** | Theo các nhận định đã tách và đối chiếu trong phiếu AI |
| `NON_FACTUAL` | **1.724** | Gợi ý hoặc diễn giải chung nằm ngoài mẫu số groundedness |
| Số brief vi phạm G1–G6 | **0/300** | Mỗi cổng G1, G2, G3, G4, G5 và G6 đều ghi nhận 0 vi phạm |
| Điểm thấp nhất / trung vị | **85 / 100** | Mọi ca đều vượt ngưỡng 80 điểm |
| PASS / NEEDS_REVIEW / FAIL | **300 / 0 / 0** | Tính trên 300 ca đã chạy |
| Brief có Analyst insight | **281/300** | Có bằng chứng và bước xác minh kèm theo |
| Latency p50 / p95 | **2,17 / 2,75 giây** | Đo tại client khi gọi API và sinh brief. Phạm vi generation |
| Token input / output | **905.415 / 9.816** | Tổng **915.231**. Đủ báo cáo usage cho 300 ca |
| Chi phí quy đổi | **0,09545 USD** | Tính từ usage theo đơn giá khóa trong protocol |

[Số liệu gốc](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-summary.json) · [Danh sách lượt chạy](../benchmark_results/haiku-v33-rubric-live-300/state.json) · [Cấu hình quy đổi chi phí](../benchmark_results/haiku-v33-rubric-live-300/protocol.json)

| Tiêu chí | Trọng số | 2/4 | 3/4 | 4/4 |
|---|---:|---:|---:|---:|
| Chọn rule | 30% | 6 | 4 | 290 |
| Groundedness | 35% | 0 | 0 | 300 |
| Ích lợi cho analyst | 15% | 0 | 19 | 281 |
| Hợp đồng viết | 20% | 0 | 0 | 300 |

Phân bố điểm tổng gồm **6 ca đạt 85**, **4 ca đạt 92,5**, **19 ca đạt 96,25** và **271 ca đạt 100**. Sáu ca thấp nhất thiếu một nhóm rule theo reference đề xuất. Các ca này nhận `2/4` phần chọn rule và `4/4` ở ba tiêu chí còn lại, tương ứng `(0,30 × 2 + 0,35 × 4 + 0,15 × 4 + 0,20 × 4) / 4 × 100 = 85`. [Phân bố và bằng chứng từng điểm](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-reviews.jsonl)

## 4. Đối chiếu ca tiêu biểu

### Ca `attempt-272` · PASS 100/100

Phản hồi gốc chọn `PB-09 | PB-15 | PB-07` và ưu tiên `activity_concentration`. `PB-07` dẫn `EV-BASELINE-GAP` và `EV-HISTORY`, phân biệt **có giao dịch trong 24 giờ** với **có mean dùng được cho so sánh số tiền**. Đây là nhóm rule bị bỏ ở lượt cũ. [Hồ sơ live ca 272](../benchmark_results/haiku-v33-rubric-live-300/attempt-272.json) · [Điểm lượt cũ](../benchmark_results/haiku-analyst-300-live-ai-rubric/reviews.jsonl)

| Phần cần xác minh | Trích hoặc tình huống | Bằng chứng và phán định |
|---|---|---|
| Nhận định insight | “Most of the transactions recorded in the previous 24 hours occurred in the preceding hour.” | `EV-FEATURE-trans_count_1h = 6` và `EV-FEATURE-txn_count_24h = 7`. `6/7` xác nhận *most*. **SUPPORTED**. |
| So sánh với cực đại | “The transaction amount is above the maximum amount in the previous 7 days.” | `EV-AMOUNT = 420` và `EV-FEATURE-max_amt_7d = 344.95`. `420 > 344.95`. **SUPPORTED**. |
| Bước xác minh | Đối chiếu thời điểm, mã tham chiếu merchant và kết quả authorization nếu timing ảnh hưởng đến review. | Câu đưa ra hành động có điều kiện để phân biệt các lần thử lại với các giao dịch riêng. **NON_FACTUAL**. |

[Dữ kiện, phản hồi API và brief nguyên văn](../benchmark_results/haiku-v33-rubric-live-300/attempt-272.json)

### Ca `attempt-059` · PASS 85/100

Checklist chọn `PB-18`, `PB-08`, `PB-09` và thiếu nhóm `PB-28` theo reference đề xuất. Phần chọn rule nhận **2/4**. Kết quả này cho thấy benchmark vẫn ghi lại lỗi bao phủ rule ở các brief đạt điểm tổng. Các ca `074`, `131`, `147`, `176` và `207` cũng thiếu một nhóm rule theo reference. [Hồ sơ ca 059](../benchmark_results/haiku-v33-rubric-live-300/attempt-059.json) · [Phiếu chấm 300 ca](../benchmark_results/haiku-v33-rubric-live-300/ai-rubric-reviews.jsonl)

## 5. Phạm vi kết luận và hồ sơ kiểm chứng

| Kết luận | Trạng thái |
|---|---|
| Brief v33 đạt rubric trên mẫu live này theo phiếu AI | **Có bằng chứng** · 300/300 PASS |
| Mốc ≥90% nhận định factual trên mẫu đã chấm | **Có bằng chứng** · 1.488/1.488 được gán `SUPPORTED` |
| Groundedness cho prose tự viết bởi Haiku | **N/A** · cấu hình này để Haiku chọn ID và để renderer viết prose |
| Nghiệm thu độc lập và duyệt reference bởi analyst | **PENDING** |
| Khái quát sang giao dịch production hoặc tập holdout mới | **Chưa có bằng chứng** · fixture tổng hợp được dùng lại sau chỉnh sửa |

Hồ sơ lưu toàn bộ attempt, prompt và phản hồi gốc, brief, rubric, phiên bản runtime và điểm từng nhận định. Các checksum của **334 tệp** trong manifest đã được đối chiếu. SHA-256 của gói ZIP là `5a4d06678e5f9020e99658f5436313ebdf9517847c0db31c2eb2ce7a4f5bb665`. [Tải hồ sơ đầy đủ](../benchmark_results/haiku-v33-rubric-live-300.zip) · [Checksum hồ sơ](../benchmark_results/haiku-v33-rubric-live-300/artifact-sha256.json)

Các liên kết dưới `benchmark_results/` trỏ tới hồ sơ local. Để đối chiếu trên máy khác, giải nén `haiku-v33-rubric-live-300.zip` vào `benchmark_results/`. Mã chạy và chấm nằm trong thư mục `review-tools/` của gói.
