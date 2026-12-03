# BÁO CÁO CHI TIẾT DỰ ÁN: FRAUD COPILOT
**Hệ thống Phát hiện Gian lận Giao dịch & Trợ lý Điều tra (Transaction Fraud Detection & Investigation Copilot)**

- **Chủ đề:** Chủ đề 5 — Nhóm 11
- **Thành viên thực hiện:**
  - Nguyễn Thế Trường — `24021651`
  - Đỗ Hoàng Khoa — `24021535`
  - Đặng Quang Vinh — `24021675`
  - Nguyễn Đức Khiêm — `24021532`
- **Từ khóa công nghệ:** `XGBoost` · `Platt Calibration` · `TreeSHAP` · `FastAPI` · `Redis ReliableQueue` · `PostgreSQL / PgBouncer` · `LLM + RAG` · `Human-in-the-loop` · `Docker Compose` · `Prometheus`

---

## Mục lục
1. [Đặt vấn đề & Mục tiêu bài toán](#1-đặt-vấn-đề--mục-tiêu-bài-toán)
2. [Giải pháp & Phạm vi mô phỏng](#2-giải-pháp--phạm-vi-mô-phỏng)
3. [Kiến trúc hệ thống & Luồng xử lý](#3-kiến-trúc-hệ-thống--luồng-xử-lý)
4. [Phân hệ Machine Learning (Hot Path)](#4-phân-hệ-machine-learning-hot-path)
5. [Phân hệ LLM + RAG & Kiểm soát Hallucination (Cold Path)](#5-phân-hệ-llm--rag--kiểm-soát-hallucination-cold-path)
6. [Benchmark thực nghiệm 3 nhà cung cấp LLM](#6-benchmark-thực-nghiệm-3-nhà-cung-cấp-llm)
7. [Quy trình nghiệp vụ Human-in-the-loop](#7-quy-trình-nghiệp-vụ-human-in-the-loop)
8. [Độ tin cậy, Bảo mật & Giám sát vận hành](#8-độ-tin-cậy-bảo-mật--giám-sát-vận-hành)
9. [Kịch bản Demo End-to-End](#9-kịch-bản-demo-end-to-end)
10. [Đánh giá tổng quan & Hướng phát triển](#10-đánh-giá-tổng-quan--hướng-phát-triển)

---

## 1. Đặt vấn đề & Mục tiêu bài toán

Trong vận hành tài chính – thanh toán, các đội ngũ kiểm soát rủi ro (Fraud Operations) thường xuyên phải đối mặt với ba nút thắt lớn khi chuyển từ **cảnh báo giao dịch** sang **quyết định điều tra**:

1. **Quá tải cảnh báo (Alert Fatigue):** Lưu lượng giao dịch lớn tạo ra số lượng giao dịch đáng ngờ vượt quá năng lực xử lý hữu hạn của chuyên viên phân tích (Fraud Analyst).
2. **Ưu tiên sai (Misprioritization):** Cảnh báo giả (False Positive) tiêu tốn phần lớn thời gian kiểm tra thủ công, trong khi các giao dịch gian lận có rủi ro cao lại có nguy cơ bị trôi hoặc xử lý chậm.
3. **Thiếu ngữ cảnh điều tra (Lack of Context):** Một điểm số rủi ro đơn lẻ (ví dụ `0.85`) không cho biết *tại sao* giao dịch bị đánh dấu, các chỉ số lịch sử liên quan là gì, và chuyên viên cần đối chiếu quy trình nghiệp vụ nào để ra quyết định nhanh và nhất quán.

**Mục tiêu cốt lõi của dự án:** Thiết kế và xây dựng một hệ thống sử dụng hiệu quả năng lực điều tra hữu hạn của con người bằng cách tách bạch **chấm điểm rủi ro tốc độ cao (ML)** khỏi **tổng hợp hồ sơ ngữ cảnh có căn cứ (LLM + RAG)**, đồng thời giữ quyền quyết định cuối cùng cho con người (**Human-in-the-loop**).

---

## 2. Giải pháp & Phạm vi mô phỏng

### 2.1. Kiến trúc giải pháp 3 lớp
1. **Lớp 1 — Chấm điểm & Phân luồng rủi ro (ML Scoring & Triage):** Chấm điểm mọi giao dịch đầu vào bằng mô hình `XGBoost` kết hợp `Platt Calibration`, xếp hạng mức rủi ro (`LOW`, `MEDIUM`, `HIGH`) và giải thích tín hiệu đóng góp (`TreeSHAP`).
2. **Lớp 2 — Trợ lý tổng hợp hồ sơ (LLM + RAG Case Brief):** Tự động kích hoạt cho các ca `MEDIUM` và `HIGH`, kết hợp dữ kiện giao dịch đã che PII với bộ hướng dẫn nghiệp vụ (*Common Fraud Investigation Playbook*) để tạo bản tóm tắt điều tra và checklist có trích dẫn nguồn.
3. **Lớp 3 — Con người quyết định (Human-in-the-loop):** Chuyên viên xem xét dữ kiện, đánh giá bản brief, bổ sung ghi chú và đưa ra quyết định xử lý hoặc chuyển cấp lên Risk Lead.

### 2.2. Phạm vi mô phỏng & Nguyên tắc an toàn
- Hệ thống hoạt động trên bộ dữ liệu mô phỏng **Kaggle Sparkov** (`fraudTrain.csv` / `fraudTest.csv`), **không kết nối hạ tầng ngân hàng thật**.
- **Không tự động chặn thẻ, không từ chối thanh toán thật và không tự kết luận gian lận** bằng AI; mọi phán quyết cuối cùng thuộc về chuyên viên và Risk Lead.
- Nhãn đánh giá `is_fraud` trong tập dữ liệu bị loại bỏ ngay từ cổng tiếp nhận ([ingest.py](Path: fraud-copilot/analyst_api/routes/ingest.py)) và lớp che PII ([pii.py](Path: fraud-copilot/scoring_worker/pipeline/pii.py)) để tránh rò rỉ nhãn vào luồng suy luận ML và LLM.

---

## 3. Kiến trúc hệ thống & Luồng xử lý

Dự án được tổ chức theo mô hình **Service-based Architecture** đóng gói bằng Docker Compose ([docker-compose.yml](Path: fraud-copilot/docker-compose.yml)), gồm các tiến trình độc lập giao tiếp bất đồng bộ qua hàng đợi Redis và dùng chung tầng lưu trữ PostgreSQL.

```mermaid
flowchart LR
  SIM["Simulator / Dashboard UI"] -->|"HTTP :8080"| NGX["Nginx Reverse Proxy"]
  NGX --> API["Analyst API (FastAPI)"]
  API -->|"ml_jobs (Redis)"| SW["Scoring Worker"]
  SW -->|"case_events (Redis)"| API
  API -->|"llm_jobs (Redis, Priority)"| LW["LLM Worker"]
  LW -->|"Playbook + LLM"| LLM["API / Ollama / Stub"]
  API & SW & LW --> PGW["PgBouncer Write"] --> PG[("PostgreSQL 16")]
  API & SW & LW --> PGR["PgBouncer Read"] --> PG
  API & SW & LW -.->|"/metrics"| PROM["Prometheus"]
```

### 3.1. Các thành phần chính trong mã nguồn
| Thành phần | Thư mục / Tệp chính | Vai trò |
|---|---|---|
| **Ingress Gateway** | [nginx/nginx.conf](Path: fraud-copilot/nginx/nginx.conf) | Cổng public duy nhất (`:8080`), giới hạn tốc độ (`limit_req` 200 req/s, burst 400), gắn `X-Request-Id` làm `trace_id`, chặn truy cập `/metrics` từ bên ngoài. |
| **Analyst API** | [analyst_api/main.py](Path: fraud-copilot/analyst_api/main.py) | Tiếp nhận giao dịch (`POST /api/v1/transactions`), cấp API Dashboard & RBAC, lắng nghe `case_events` để đẩy job sang `llm_jobs`, chạy vòng lặp kiểm tra Drift định kỳ và bộ điều khiển Simulator. |
| **Scoring Worker** | [scoring_worker/main.py](Path: fraud-copilot/scoring_worker/main.py) | Luồng Hot Path: validate schema, che PII, tính feature lịch sử từ DB, suy luận XGBoost + calibrate, phân luồng rủi ro và ghi DB. |
| **Model Service** | [model_service/main.py](Path: fraud-copilot/model_service/main.py) | Microservice HTTP nội bộ (`:8010/v1/predict`) bọc cùng pipeline suy luận `scoring_worker.pipeline.inference` để phục vụ dự đoán độc lập và thu thập metrics. |
| **LLM Worker** | [llm_worker/main.py](Path: fraud-copilot/llm_worker/main.py) | Luồng Cold Path: nhận job ưu tiên (`HIGH` trước `MEDIUM`), truy xuất playbook, gọi LLM, kiểm tra grounding/citation và lưu `case_briefs`. |
| **Hạ tầng chung** | [fraud_common/](Path: fraud-copilot/fraud_common/), [db/init.sql](Path: fraud-copilot/db/init.sql) | `ReliableQueue` (Redis + Lua), `Database` (pool read/write qua PgBouncer), `CircuitBreaker`, `schemas.py` (Data Contract chung), metrics Prometheus. |

### 3.2. Tách biệt Hot Path và Cold Path
- **Hot Path (Chấm điểm thời gian thực, không phụ thuộc LLM):**
  Mục tiêu thiết kế đạt $p95 \le 500\text{ ms}$ từ bước kiểm tra dữ liệu đến lúc phân luồng rủi ro ([scoring_worker/processor.py](Path: fraud-copilot/scoring_worker/processor.py#L88-L90) có log cảnh báo nếu vượt 500 ms):
  1. `Validate schema` ([validation.py](Path: fraud-copilot/scoring_worker/pipeline/validation.py)): kiểm tra tính hợp lệ của trường số tiền, thời gian, định dạng giao dịch.
  2. `Mask PII` ([pii.py](Path: fraud-copilot/scoring_worker/pipeline/pii.py)): loại bỏ `first`, `last`, `street`, `dob`, `is_fraud`; che `cc_num` thành `************1234` và băm định danh tài khoản thành `account_hash_id` bằng `SHA-256` kèm salt (`PII_SALT`).
  3. `Compute features` ([features.py](Path: fraud-copilot/scoring_worker/pipeline/features.py)): trích xuất đặc trưng giao dịch + truy vấn lịch sử quá khứ theo `account_hash_id`.
  4. `XGBoost + Platt Calibration` ([inference.py](Path: fraud-copilot/scoring_worker/pipeline/inference.py)): tính `raw_model_score`, hiệu chỉnh xác suất `calibrated_prob`, sinh giải thích `TreeSHAP`.
  5. `Risk Routing` ([routing.py](Path: fraud-copilot/scoring_worker/pipeline/routing.py)):
     - **`LOW`**: Lưu `scoring_results`, `cases`, `audit_log`; không tự động tạo brief (analyst có thể yêu cầu tạo thủ công nếu cần).
     - **`MEDIUM` / `HIGH`**: Sau khi commit DB thành công, phát event `case_created` vào Redis `case_events` (độ ưu tiên `0` cho `HIGH`, `1` cho `MEDIUM`) để Analyst API tạo bản ghi `case_briefs` (`PENDING`) và đẩy vào hàng đợi `llm_jobs`.
     - **`INVALID / ERROR`**: Ghi nhận trạng thái `MANUAL_FALLBACK_UNSCORED` vào `scoring_results` và đưa vào bảng `unscored_queue` để chuyên viên xử lý riêng — **tuyệt đối không gán nhầm thành `LOW`**.
- **Cold Path (Sinh hồ sơ giải thích bất đồng bộ):**
  Chạy hoàn toàn tách rời khỏi Hot Path thông qua hàng đợi `llm_jobs`. Nếu LLM chậm, hết hạn mức, hoặc gặp sự cố, tốc độ chấm điểm và phân luồng giao dịch trên Hot Path không bị ảnh hưởng.

---

## 4. Phân hệ Machine Learning (Hot Path)

### 4.1. Dữ liệu & Quy trình huấn luyện ([ml_pipeline/](Path: fraud-copilot/ml_pipeline/), [ml_pipeline/config.json](Path: fraud-copilot/ml_pipeline/config.json))
- **Dữ liệu nguồn:** Bộ Sparkov Fraud Detection (`data/fraudTrain.csv` và `data/fraudTest.csv`).
- **Chia dữ liệu chống rò rỉ tương lai (Chronological Split):**
  - `fraudTrain.csv` được sắp xếp theo thời gian và tách thành tập `train` (85% cũ nhất) và tập `validation` (15% gần nhất — `split.validation_ratio = 0.15`, theo cấu hình và [README.md](Path: fraud-copilot/README.md#L179)).
  - `fraudTest.csv` được giữ nguyên làm tập kiểm thử độc lập (`hold-out test`), chỉ kế thừa lịch sử thẻ quá khứ mà không làm rò rỉ thông tin tương lai.
- **Tập 24 đặc trưng đầu vào (`feature_columns` trong [fraud_xgboost.json](Path: fraud-copilot/data/models/fraud_xgboost.json#L51-L73)):**
  - *Đặc trưng giao dịch:* `merchant`, `category`, `amt`, `city_pop`, `transaction_hour`, `transaction_dayofweek`, `is_weekend`, `customer_age`, `customer_merchant_distance_km`. Tháng và ngày trong tháng đã bị bỏ vì model học thuộc lịch của giai đoạn train.
  - *Đặc trưng lịch sử trượt (chỉ tính trên các giao dịch trước thời điểm giao dịch hiện tại):* `time_since_last_trans_sec`, `trans_count_1h`, `trans_count_24h`, `trans_count_7d`, `sum_amt_24h`, `avg_amt_7d`, `std_amt_7d`, `max_amt_7d`, `amt_to_avg_7d_ratio`, `amt_to_max_7d_ratio`.
  - *Giao dịch liền trước của thẻ:* `prev_amt`, `amt_to_prev_ratio`, `time_since_prev2_sec`, `prev_merchant_distance_km`, `speed_from_prev_kmh` (thử nghiệm chọn bộ feature: [docs/evaluation/README.md](evaluation/README.md#6-thử-nghiệm-cải-thiện-model)).
- **Huấn luyện & Hiệu chỉnh xác suất:**
  - Mô hình **XGBoost** (`n_estimators = 1000`, `max_depth = 6`, `learning_rate = 0.1`, `subsample = colsample_bytree = 1.0`, `early_stopping_rounds = 100`, dừng tốt nhất tại vòng `best_iteration = 995`).
  - Hiệu chỉnh xác suất bằng **Platt scaling** trên log-odds (`slope = 0.6531`, `intercept = -1.1116`) giúp đường cong xác suất trơn mượt, phản ánh đúng xác suất hậu nghiệm phục vụ phân tầng ngưỡng (`Brier score = 0.000291` trên tập test).

### 4.2. Kết quả đánh giá trên tập Test (Offline)
Theo metadata của artifact `xgb-20261203101721` tại [fraud_xgboost.json](Path: fraud-copilot/data/models/fraud_xgboost.json#L21-L37) (ngưỡng phân loại `threshold = 0.5`):

| Chỉ số đánh giá | Giá trị trên Test | Ghi chú |
|---|---:|---|
| **PR-AUC** | **98,27%** (`0.98272`) | Chỉ số trọng tâm cho dữ liệu mất cân bằng nặng |
| **ROC-AUC** | **99,92%** (`0.99921`) | Khả năng phân tách hai lớp |
| **Precision** | **97,75%** (`0.97751`) | Tỷ lệ cảnh báo đúng trong số các ca dự đoán gian lận |
| **Recall** | **93,19%** (`0.93193`) | Tỷ lệ phát hiện được trong tổng số ca gian lận thật |
| **F1-Score** | **95,42%** (`0.95418`) | Trung bình điều hòa Precision & Recall |
| **Confusion Matrix** | `TP: 1.999 \| FP: 46 \| FN: 146 \| TN: 553.528` | Tổng `555.719` giao dịch test |
| **Recall@Top 1%** | **99,11%** (`2.126 / 2.145` ca) | Trong top `5.558` giao dịch rủi ro cao nhất |
| **Precision@Top 1%** | **38,25%** | Độ chính xác trong nhóm Top 1% ưu tiên |

### 4.3. Chính sách phân luồng Triage
Các ngưỡng được lưu khởi tạo trong bảng `threshold_configs` ([db/init.sql](Path: fraud-copilot/db/init.sql#L36-L38)) khớp với `recommended_triage` của artifact, và Admin có thể cập nhật động qua giao diện mà không cần train lại model:

| Nhóm rủi ro | Điều kiện xác suất ($p$) | Hành động hệ thống |
|---|---|---|
| **LOW** | $p < 0,004$ | Lưu `scoring_results` và `cases`; không tự tạo brief (cho phép tạo thủ công nếu cần). |
| **MEDIUM** | $0,004 \le p < 0,50$ | Tự động đẩy job tạo brief với độ ưu tiên thường (`priority = 1`). |
| **HIGH** | $p \ge 0,50$ | Tự động đẩy job tạo brief với độ ưu tiên cao nhất (`priority = 0`), hiển thị lên đầu hàng đợi review. |

---

## 5. Phân hệ LLM + RAG & Kiểm soát Hallucination (Cold Path)

### 5.1. Kiến trúc RAG & Grounded Brief (`explained-brief-v2`)
Hệ thống **không huấn luyện lại (fine-tune) LLM** mà kết hợp dữ kiện đã xác thực của từng ca với cơ sở tri thức nghiệp vụ:
- **Knowledge Base:** Tệp [knowledge/common_playbook.json](Path: fraud-copilot/knowledge/common_playbook.json) (`common-fraud-investigation-playbook`, phiên bản `2.1-detailed-ml-playbook-en`), gồm các quy tắc có mã `section_id` và `rule_code` (ví dụ `PB-01` đến `PB-29`).
- **Retriever linh hoạt ([rag.py](Path: fraud-copilot/llm_worker/rag.py)):**
  - `ApprovedPlaybookRetriever` (`LLM_RETRIEVER=playbook`): xếp hạng rule áp dụng dựa trên tín hiệu giao dịch và bối cảnh thiếu/đủ dữ liệu lịch sử (không cần model embedding).
  - `SemanticRetriever` (`LLM_RETRIEVER=ollama`): mã hóa truy vấn và nội dung playbook bằng `embeddinggemma:300m` (có cache vector playbook trong 300 giây) để tìm ngữ cảnh tương đồng ngữ nghĩa.
- **Hợp đồng đa nhà cung cấp ([llm_client.py](Path: fraud-copilot/llm_worker/llm_client.py)):** Hỗ trợ chuyển đổi cấu hình giữa `api` ([api_client.py](Path: fraud-copilot/llm_worker/api_client.py) tương thích OpenAI Chat Completions), `ollama` ([local_integration.py](Path: fraud-copilot/llm_worker/local_integration.py)) và `stub` (mô phỏng offline).

### 5.2. Các lớp kiểm soát Hallucination & An toàn
Để ngăn LLM bịa số liệu, lộ PII hoặc vượt quyền đưa ra kết luận gian lận, [llm_worker/processor.py](Path: fraud-copilot/llm_worker/processor.py) và [llm_worker/narrative.py](Path: fraud-copilot/llm_worker/narrative.py) áp đặt chuỗi kiểm soát nhiều tầng:

1. **Allowlist & Data-Gap Projection (`project_evidence`):** Chỉ đưa vào prompt các trường số học hợp lệ từ `payload_masked` và các đóng góp `TreeSHAP`. Khi giao dịch chưa có lịch sử 24h hoặc 7d, hệ thống gắn nhãn gap (`EV-HISTORY-GAP`, `EV-BASELINE-GAP`...) thay vì để model hiểu nhầm giá trị 0 là hành vi bình thường.
2. **Constrained Decoding & Placeholder Enforcement:**
   - Yêu cầu LLM trả về JSON đúng schema `checklist_ids` (1–3 mã rule) và `rationales`.
   - `validate_rationales()` **cấm model tự gõ chữ số trực tiếp** trong lời giải thích (trừ nhãn cửa sổ `1 hour`, `24 hours`, `7 days`); mọi giá trị số phải viết dưới dạng placeholder như `{{EV-AMOUNT}}` để backend tự điền đúng giá trị gốc đã xác thực.
   - Chặn các cụm từ rò rỉ prompt nội bộ hoặc suy diễn hành động chưa làm (*"card was blocked"*, *"customer was contacted"*).
3. **Citation Grounding ([grounding.py](Path: fraud-copilot/llm_worker/grounding.py)):** Kiểm tra mọi `rule_code`, `section_id` và `quote` trong brief phải khớp nguyên văn với chunk được truy xuất từ playbook.
4. **Kiểm soát tài nguyên & Fallback:**
   - Bảo vệ lời gọi LLM bằng `asyncio.wait_for` (`LLM_JOB_TIMEOUT_S`), retry tối đa 3 lần (`LLM_MAX_ATTEMPTS`), và `CircuitBreaker` ([resilience.py](Path: fraud-copilot/fraud_common/resilience.py): mở mạch trong 30 giây sau 5 lỗi liên tiếp).
   - Kiểm tra hậu kiểm `BRIEF_TOKEN_BUDGET = 5000` token sau khi nhận phản hồi (lưu ý đây là ngưỡng kiểm soát sau inference để đánh dấu vượt ngân sách, không phải trần cắt chi phí trước khi gọi API).
   - **Rule-based Fallback ([fallback.py](Path: fraud-copilot/llm_worker/fallback.py)):** Khi hết retry hoặc circuit breaker mở (`FAILED` / `FAILED_TIMEOUT`), worker tự động sinh brief dựa trên luật tĩnh từ tín hiệu ML, giữ nguyên hoàn toàn case và điểm rủi ro để analyst không bị gián đoạn công việc.

---

## 6. Benchmark thực nghiệm 3 nhà cung cấp LLM

*(Tổng hợp từ kết quả benchmark nội bộ của nhóm trình bày trên Slide 11–13; mã nguồn kịch bản đo nằm tại [benchmarks/compare_llm.py](Path: fraud-copilot/benchmarks/compare_llm.py)).*

### 6.1. Thiết kế thực nghiệm
- **Quy mô:** `36 ca kiểm thử` × `3 mô hình` = **`108 cặp model–case`**.
- **Các mô hình đánh giá:**
  1. `Qwen2.5 3B` — chạy local qua Ollama.
  2. `Gemini 3.5 Flash-Lite` — gọi qua Cloud API.
  3. `Claude Haiku v29` — gọi qua Cloud API.
- **Tiêu chí đo:** Tỷ lệ sinh brief hợp lệ ngay lần đầu (`%`), độ chính xác đạt checklist theo tham chiếu (`%`), độ trễ `Mean / p50 / p95` (giây), và chi phí API cho lượt đo.

### 6.2. Bảng tổng hợp kết quả benchmark
| Mô hình | Provider | Brief hợp lệ | Đạt checklist | Latency Mean | Latency p50 | Latency p95 | Chi phí / 36 ca |
|---|---|---:|---:|---:|---:|---:|---:|
| **Qwen2.5 3B** | Ollama (local) | 100,0% | 72,2% | 9,04 s | 9,48 s | 11,88 s | \$0 (nội bộ) |
| **Gemini 3.5 Flash-Lite** | Cloud API | 97,2% | 86,1% (`31/36`) | 3,18 s | 2,58 s | 6,60 s | — |
| **Claude Haiku v29** | Cloud API | **100,0%** | **100,0% (`36/36`)** | **1,94 s** | **1,75 s** | **2,66 s** | **\$0,0121** (`~$0,000336/ca`) |

### 6.3. Phân tích & Khuyến nghị lựa chọn
- **Claude Haiku v29 dẫn đầu toàn diện:** Đạt checklist `36/36 (100%)` (+27,8 điểm % so với Qwen2.5 3B), tốc độ trung bình `1,94 s` (nhanh gấp **4,66×** so với Qwen2.5 3B), với chi phí rất thấp (~0,000336 USD/ca).
- **Khuyến nghị kiến trúc triển khai:**
  - **Ưu tiên Cloud API (Claude)** làm provider chính để đảm bảo chất lượng tuân thủ checklist/grounding và trải nghiệm thời gian thực cho chuyên viên.
  - **Giữ Qwen2.5 3B (Ollama local)** làm phương án thay thế offline/không mất phí API, phù hợp cho môi trường nội bộ hoặc thử nghiệm không kết nối Internet *(lưu ý thực tế khi vận hành cần lưu tâm rằng các model 3B–4B dễ vi phạm quy tắc placeholder số học của `narrative.py` hơn model lớn)*.

---

## 7. Quy trình nghiệp vụ Human-in-the-loop

Toàn bộ API xử lý hồ sơ nằm trong [analyst_api/routes/cases.py](Path: fraud-copilot/analyst_api/routes/cases.py) và giao diện web tại [static/](Path: fraud-copilot/static/), phân quyền chặt chẽ theo 3 vai trò (`analyst`, `risk_lead`, `admin`):

```mermaid
stateDiagram-v2
  [*] --> OPEN: "Case MEDIUM / HIGH tạo mới"
  OPEN --> IN_REVIEW: "Analyst thêm Note"
  OPEN --> NEEDS_MORE_INFO: "Yêu cầu bổ sung thông tin"
  OPEN --> CONFIRMED_SIMULATED: "Xác nhận dữ liệu mô phỏng"
  OPEN --> CONFIRMED_FRAUD: "Outcome: Gian lận"
  OPEN --> DISMISSED: "Outcome: An toàn"
  OPEN --> ESCALATED: "Chuyển cấp Risk Lead"
  IN_REVIEW --> ESCALATED
  IN_REVIEW --> CONFIRMED_FRAUD
  IN_REVIEW --> DISMISSED
  ESCALATED --> CLOSED: "Risk Lead: CLOSE"
  ESCALATED --> RETURNED: "Risk Lead: RETURN"
```

- **Fraud Analyst (`analyst1`, `analyst2`):**
  - Lọc hàng đợi theo mức độ ưu tiên (`HIGH`/`MEDIUM`/`LOW`), trạng thái brief (`No brief`, `Pending`, `Running`, `Ready`, `Failed`, `Failed (timeout)`), khoảng xác suất, loại merchant và thời gian.
  - Xem thông tin giao dịch đã che PII, các đóng góp đặc trưng TreeSHAP, bản brief kèm citation nguồn playbook, và yêu cầu tạo lại brief (`POST /api/v1/cases/{case_id}/brief:regenerate`, giới hạn 3 lần/giờ/case).
  - Thực hiện hành động điều tra (`NOTE`, `NEEDS_MORE_INFO`, `CONFIRM_SIMULATED`, `ESCALATE`) hoặc phân loại kết luận (`CONFIRMED_FRAUD`, `DISMISSED`, `INSUFFICIENT_EVIDENCE`).
- **Risk Lead (`lead1`):** Tiếp nhận các ca `ESCALATED` để đóng hồ sơ (`CLOSE`) hoặc trả lại cho analyst điều tra tiếp (`RETURN`).
- **Administrator (`admin`):** Điều chỉnh ngưỡng triage (`threshold_configs`), kiểm soát cấu hình tiêm lỗi mô phỏng (`fault-injection`) và theo dõi độ sâu các hàng đợi Redis.

---

## 8. Độ tin cậy, Bảo mật & Giám sát vận hành

### 8.1. Độ tin cậy bất đồng bộ ([fraud_common/queues.py](Path: fraud-copilot/fraud_common/queues.py))
- Hàng đợi `ReliableQueue` trên Redis hỗ trợ cơ chế **At-least-once delivery** với 3 vùng dữ liệu cho mỗi hàng đợi (`ml_jobs`, `case_events`, `llm_jobs`):
  - `<name>:ready` (`ZSET`): sắp xếp theo `priority * 10^13 + epoch_ms` để ca `HIGH` luôn được bốc trước nhưng vẫn đảm bảo FIFO trong cùng mức ưu tiên.
  - `<name>:processing` (`HASH`): dùng Lua script `_POP_LUA` chuyển atomic từ `ready` sang `processing` kèm hạn chót `visibility_timeout`.
  - `<name>:dead` (`LIST`): chứa các job thất bại quá `max_attempts`, kích hoạt handler fallback (`handle_dead`).
- **Cơ chế tự phục hồi (Reaper & Idempotency):** Vòng lặp `reaper_loop` quét các job quá `visibility_timeout` (do worker chết giữa chừng) để trả lại về `ready`. Mọi lệnh ghi DB (`transactions`, `scoring_results`, `cases`, `case_briefs`) đều đảm bảo **idempotent** (`ON CONFLICT DO NOTHING`, kiểm tra `generation_id` và `attempts`) để không tạo trùng lặp khi job được giao lại.

### 8.2. Bảo mật & Truy vết (Security & Traceability)
- **Xác thực & Phân quyền ([analyst_api/auth.py](Path: fraud-copilot/analyst_api/auth.py)):** Mật khẩu băm bằng `scrypt` kèm salt ngẫu nhiên; phiên làm việc dùng JWT (`HS256`, TTL 8 giờ); luồng Simulator/Ingest xác thực qua header `X-API-Key`; phân quyền RBAC trên từng endpoint bằng `Depends(require_roles(...))`.
- **Bảo vệ dữ liệu nhạy cảm:** Số thẻ được che còn 4 số cuối (`masked_cc_num`), mã tài khoản được băm `SHA-256` với `PII_SALT`, các trường định danh cá nhân (`first`, `last`, `street`, `dob`) bị loại bỏ trước khi lưu DB và gửi tới LLM. Secrets tách qua biến môi trường (`.env`).
- **Truy vết đầu-cuối (End-to-End Traceability):** Mọi request mang `trace_id` xuyên suốt Nginx $\rightarrow$ API $\rightarrow$ Redis $\rightarrow$ Workers $\rightarrow$ PostgreSQL (`audit_log` dạng append-only). Bản ghi lưu đủ `data_version`, `model_version`, `threshold_config_version`, và `playbook_version`.

### 8.3. Giám sát & Cảnh báo ([prometheus/alerts.yml](Path: fraud-copilot/prometheus/alerts.yml), [monitoring.py](Path: fraud-copilot/analyst_api/routes/monitoring.py))
- **Metrics Prometheus:** Thu thập tại `/metrics` của `analyst-api`, `model-service`, `scoring-worker` (`:9101`) và `llm-worker` (`:9102`), đo độ trễ từng công đoạn (`fraud_stage_seconds`), throughput, queue depth (`ready/processing/dead`), và tỷ lệ lỗi.
- **Giám sát Drift (FR-10):** Định kỳ mỗi 60 giây (`DRIFT_MONITOR_INTERVAL_S`), Analyst API tính chỉ số **PSI (Population Stability Index)** cho 16 đặc trưng và phân bố xác suất dự đoán so với baseline trên validation split (`< 0.10`: ổn định; `0.10–0.25`: lệch vừa; `>= 0.25`: cảnh báo lệch đáng kể).

---

## 9. Kịch bản Demo End-to-End

1. **Khởi động toàn bộ stack:**
   ```powershell
   docker compose up --build -d
   docker compose ps
   ```
   *(Nếu sử dụng Cloud API cho LLM, khởi động kèm `-f docker-compose.api.yml` với `LLM_API_KEY` trong `.env`; nếu demo offline nhẹ máy, đặt `LLM_PROVIDER=stub`).*
2. **Truy cập Dashboard:** Mở trình duyệt tại `http://localhost:8080/`, đăng nhập bằng tài khoản `analyst1 / analyst123` hoặc `lead1 / lead123`.
3. **Phát lại giao dịch mô phỏng (Replay 10 TPS):** Kích hoạt Simulator ngay trên giao diện hoặc chạy CLI:
   ```powershell
   docker compose --profile sim run --rm simulator --csv /data/fraudTest.csv --tps 10 --limit 500
   ```
4. **Quan sát luồng chuẩn (Happy Path):**
   - Theo dõi các chỉ số tổng giao dịch đã chấm, p95 latency, và phân bổ `LOW / MEDIUM / HIGH`.
   - Mở một case `HIGH` trên Review Queue để kiểm tra thông tin giao dịch đã che PII, các yếu tố đóng góp TreeSHAP, bản brief LLM kèm citation từ playbook.
   - Thực hiện thêm ghi chú (`NOTE`), chuyển cấp (`ESCALATE`) bằng tài khoản Analyst, sau đó đăng nhập `lead1` để đóng/trả hồ sơ (`CLOSE` / `RETURN`) và kiểm tra lịch sử audit log.
5. **Demo khả năng chịu lỗi (Fault Tolerance):**
   - *Lỗi dữ liệu / ML Timeout:* Tiêm lỗi qua Simulator (`--ml-fault-rate 0.5 --ml-latency-ms 2500`) để quan sát các giao dịch không hợp lệ/quá tải chuyển về `MANUAL_FALLBACK_UNSCORED` trong `unscored_queue` thay vì rơi nhầm sang `LOW`.
   - *Lỗi LLM Provider:* Đặt `LLM_STUB_FAIL_RATE=1.0` hoặc ngắt kết nối provider để quan sát Circuit Breaker kích hoạt và worker tự động tạo **brief rule-based** (`FAILED_TIMEOUT`) mà không làm gián đoạn Hot Path.

---

## 10. Đánh giá tổng quan & Hướng phát triển

### 10.1. Phân tách bằng chứng hiện có và mục tiêu cần kiểm chứng
Nhằm đảm bảo tính trung thực khoa học trong báo cáo nghiệm thu (tương ứng Slide 18):

| Nhóm đánh giá | Trạng thái & Số liệu cụ thể |
|---|---|
| **Đã có bằng chứng thực nghiệm** | • **Mô hình ML (XGBoost `xgb-20261203101721`):** PR-AUC **98,27%**, F1 **95,42%**, Recall@Top 1% **99,11%** trên 555.719 giao dịch test offline.<br>• **Benchmark LLM (36 ca × 3 mô hình):** Claude Haiku v29 đạt checklist **36/36 (100%)**, latency trung bình **1,94 s**.<br>• **Kiến trúc & Kiểm thử phần mềm:** Toàn bộ pipeline 3 tiến trình, hàng đợi Redis ReliableQueue, DB schema, PII masking, RBAC, Drift monitor (PSI) và bộ pytest tích hợp đã được triển khai hoàn chỉnh trong mã nguồn. |
| **Mục tiêu thiết kế (chưa xác nhận benchmark toàn tải tại máy demo)** | • Độ trễ Hot Path $p95 \le 500\text{ ms}$ khi chạy tải đồng thời.<br>• Ngưỡng chịu tải mục tiêu: Replay `10 TPS`, Load test `50 TPS`, Stress test `100 TPS`. |
| **Hạng mục cần kiểm chứng thêm** | • Đo p95 latency end-to-end (Ingress $\rightarrow$ DB) trên phần cứng triển khai thực tế.<br>• Thống kê tỷ lệ rơi vào fallback rule-based trong điều kiện nghẽn API/local.<br>• Đánh giá thời gian xử lý trung bình của chuyên viên khi có/không có Copilot Brief. |

### 10.2. Hướng mở rộng tương lai
1. **Chuyển đổi tầng lưu trữ & đọc/ghi thật:** Tách Read Replica PostgreSQL vật lý cho `pgbouncer-read` thay vì trỏ chung về Primary như cấu hình demo hiện tại.
2. **Nâng cấp hệ thống giám sát & cảnh báo:** Tích hợp webhook Slack/Alertmanager cho các ngưỡng PSI Drift, Unscored Rate và p95 Latency trong [prometheus/alerts.yml](Path: fraud-copilot/prometheus/alerts.yml).
3. **Tối ưu hóa mô hình ngôn ngữ nội bộ (nếu triển khai On-premise):** Áp dụng few-shot prompting hoặc fine-tune LoRA nhẹ trên tập dữ liệu tổng hợp nhằm giúp các mô hình nhỏ (3B–4B) tuân thủ 100% định dạng placeholder `{{EV-*}}` và ràng buộc grounding như Cloud API.
