# Fraud Copilot

Fraud Copilot là một pipeline xử lý giao dịch gian lận bất đồng bộ, gồm Analyst API,
Scoring Worker, LLM Worker, Redis, PostgreSQL, PgBouncer và dashboard web cho analyst.
Toàn bộ stack có thể chạy bằng Docker Compose.

> **Trạng thái hiện tại:** hạ tầng giao tiếp, hợp đồng dữ liệu, retry/timeout,
> circuit breaker, RBAC, audit log, metrics và dashboard đã có implementation. LLM hỗ trợ
> API online, Ollama và stub. Scoring Worker dùng artifact XGBoost có sẵn trong repo.
> Để chấm và trải nghiệm dự án, bắt đầu với [chạy nhanh bằng Docker](#chạy-nhanh-bằng-docker).

## Chạy nhanh bằng Docker

Hướng dẫn này dùng để cài và chạy demo trên máy cá nhân. Docker Compose cài
các dịch vụ và dependency Python trong container. Model XGBoost đã có trong repo.

### 1. Cài Git và Docker

- Cài Git theo hệ điều hành, rồi mở terminal mới. [Tải Git](https://git-scm.com/install/)
- Tải và chạy bộ cài Docker Desktop, sau đó mở Docker Desktop và chờ Docker Engine
  khởi động. Docker Desktop đã có Docker Compose. [Cài Docker Desktop](https://docs.docker.com/get-docker/desktop/)
- Trên Windows, chọn WSL 2 nếu bộ cài hỏi backend. Nếu máy chưa có WSL, chạy
  `wsl --install` trong PowerShell mở với quyền quản trị rồi khởi động lại máy.
  [Cài WSL](https://learn.microsoft.com/en-us/windows/wsl/install)

Mở terminal và chạy các lệnh kiểm tra sau.

```sh
git --version
docker version
docker compose version
```

`docker version` cần hiển thị cả phần **Client** và **Server**.

### 2. Tải mã nguồn

Dùng các lệnh sau để tải mã nguồn vào thư mục hiện tại và mở thư mục dự án.

```sh
git clone https://github.com/vinhomes1311/fraud-copilot.git
cd fraud-copilot
```

Nếu đã clone repo, mở terminal trong thư mục `fraud-copilot`. Chạy các lệnh
còn lại từ thư mục này.

### 3. Tạo tệp `.env` và chọn chế độ LLM

Trên Windows, tạo `.env` từ tệp mẫu bằng PowerShell.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Trên macOS hoặc Linux, dùng lệnh sau trong terminal.

```sh
[ -f .env ] || cp .env.example .env
```

Mở `.env` trong trình soạn thảo và chọn chế độ phù hợp.

- **Demo với LLM giả lập.** Đổi `LLM_PROVIDER=api` thành `LLM_PROVIDER=stub` và
  để trống `LLM_API_KEY`. Scoring vẫn dùng model XGBoost có sẵn.
- **Dùng Claude Haiku.** Giữ `LLM_PROVIDER=api` và điền API key vào `LLM_API_KEY`
  trong `.env`. Tạo brief có thể phát sinh phí API. [Cách tạo API key](https://platform.claude.com/docs/en/get-api-key)

### 4. Chuẩn bị dữ liệu replay (tùy chọn)

Để phát lại giao dịch trên dashboard, tải và giải nén bộ dữ liệu Sparkov.
[Tải dataset trên Kaggle](https://www.kaggle.com/datasets/kartik2112/fraud-detection)

- Đặt `fraudTest.csv` vào `data/fraudTest.csv` để phát lại giao dịch.
- Đặt `fraudTrain.csv` vào `data/fraudTrain.csv` để nạp lịch sử thẻ trước khi phát lại.

Bạn có thể bỏ qua bước này và thử bằng giao dịch tổng hợp ở bước 7.

### 5. Khởi động và kiểm tra

```sh
docker compose up --build -d
docker compose ps
```

Lần đầu Docker cần tải và build image. Khi `analyst-api` báo `healthy`, mở
<http://localhost:8080/healthz> trong trình duyệt và kiểm tra phản hồi `{"status":"ok"}`.

### 6. Đăng nhập dashboard

Mở <http://localhost:8080/> trên máy chạy Docker và đăng nhập bằng tài khoản demo.
Dùng `analyst1` để xem **Review Queue** hoặc `admin` để mở **System Monitoring**.

| Username | Password | Role |
|---|---|---|
| `analyst1` | `analyst123` | Analyst |
| `analyst2` | `analyst123` | Analyst |
| `lead1` | `lead123` | Risk Lead |
| `admin` | `admin123` | Admin |

Các thành viên trong cùng mạng có thể dùng `http://<IP-máy-host>:8080` nếu firewall
cho phép. Nếu triển khai trên máy chủ public, chia sẻ URL của máy chủ.

### 7. Gửi giao dịch thử

Lệnh dưới đây gửi 30 giao dịch tổng hợp. Mở **Review Queue** bằng tài khoản
analyst để xem kết quả.

```sh
docker compose --profile sim run --build --rm simulator python -m simulator.replay --url http://nginx --tps 10 --limit 30
```

Nếu đã chuẩn bị CSV, đăng nhập bằng `admin` để điều khiển replay ở **System Monitoring**,
trong panel **Cases per Second**. Lệnh sau phát lại `fraudTrain.csv` trực tiếp từ terminal.

```sh
docker compose --profile sim run --build --rm simulator python -m simulator.replay --url http://nginx --csv /data/fraudTrain.csv --tps 10 --limit 300 --labels /data/labels.csv
```

Nếu đã cấu hình Claude Haiku, dùng lệnh sau để kiểm tra scoring và brief từ API.
Lệnh in mã giao dịch để tìm trong **Review Queue** và có thể tính phí API.

```sh
docker compose exec -T analyst-api python -m simulator.submission_smoke
```

### Thử Fault Injection và simulator trên dashboard

Tài khoản Admin có mục **Fault Injection** để mô phỏng
dữ liệu sai, lỗi/độ trễ ML và LLM. Lỗi dịch vụ áp dụng runtime cho các job mới;
ML sẽ retry rồi chuyển sang Manual Review, còn LLM dùng brief rule-based khi hết
lượt. Giao dịch lỗi không bị tự động hạ thành LOW; mọi thay đổi được ghi audit.

Loại lỗi **Label leakage** gửi một giao dịch hợp lệ kèm nhãn thật `is_fraud` (0 hoặc 1).
API phải bỏ nhãn trước khi đưa job vào hàng đợi: kết quả hiển thị thông báo "Label
leakage blocked", xác suất model của giao dịch, và counter `fraud_label_leak_dropped_total`
tăng 1. Gửi cùng giao dịch với `is_fraud = 1` và `is_fraud = 0` để thấy xác suất không đổi.

Trong dashboard, simulator tự bắt đầu phát lại dữ liệu test ở lần đăng nhập đầu tiên nếu chưa từng được
điều khiển. Trạng thái,
tiến độ và tốc độ được lưu dùng chung trên server nên các tab dashboard đồng bộ với nhau; dừng ở một tab
sẽ dừng ở các tab còn lại. Có thể chỉnh tốc độ từ 1 đến 1.000 giao dịch/giây; tốc độ mới có hiệu lực từ
lượt gửi tiếp theo. Đây là tốc độ phát yêu cầu mục tiêu, tốc độ xử lý thực tế còn phụ thuộc tài nguyên
hệ thống. Đóng tab không tự dừng simulator; dùng nút **Dừng simulator** để dừng hoặc chạy lại.
Video chó truy vết nằm cạnh nút simulator và chỉ phát khi simulator hoạt động. Review queue hiển thị cả LOW,
nhưng chỉ MEDIUM/HIGH được tạo brief. Mục Analytics chỉ hiển thị MEDIUM/HIGH,
được sắp xếp theo xác suất giảm dần; chọn một dòng để xem chi tiết và brief nếu
có.

### Xem log và dừng ứng dụng

Theo dõi log của API và hai worker. Nhấn `Ctrl+C` để thoát màn hình log.

```bash
docker compose logs -f analyst-api scoring-worker llm-worker
```

Dừng các container bằng lệnh sau.

```bash
docker compose down
```

Chỉ dùng tùy chọn `-v` khi muốn xóa các volume Docker của stack, gồm dữ liệu
PostgreSQL, Redis và Prometheus.

```bash
docker compose down -v
```

### Cổng mặc định

| Thành phần | Cổng | Ghi chú |
|---|---:|---|
| Nginx / dashboard / API gateway | `8080` | Mở trên các giao diện mạng của máy host |
| Analyst API, PostgreSQL, Redis, PgBouncer và Prometheus | Mạng Compose | Truy cập qua service name từ container |

## Mục lục

- [Chạy nhanh bằng Docker](#chạy-nhanh-bằng-docker)
- [Kiến trúc](#kiến-trúc)
- [Yêu cầu](#yêu-cầu)
- [Thiết lập và train model](#thiết-lập-và-train-model)
- [Dùng LLM online qua API](#dùng-llm-online-qua-api)
- [Dashboard](#dashboard)
- [API](#api)
- [Simulator](#simulator)
- [Cấu hình](#cấu-hình)
- [Observability](#observability)
- [Test và benchmark](#test-và-benchmark)
- [Cơ chế xử lý lỗi](#cơ-chế-xử-lý-lỗi)
- [Sao lưu và khôi phục](#sao-lưu-và-khôi-phục)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)

## Kiến trúc

```mermaid
flowchart LR
  SIM[Simulator] -->|POST /transactions + X-API-Key| NGX[Nginx]
  UI[Dashboard] -->|JWT| NGX
  NGX --> API[Analyst API]
  API -->|ml_jobs| SW[Scoring Worker]
  SW -->|case_events| API
  API -->|llm_jobs| LW[LLM Worker]
  LW --> RAG[Playbook + LLM: API / Ollama / stub]
  API & SW & LW --> PGW[PgBouncer write] --> PG[(PostgreSQL)]
  API & SW & LW --> PGR[PgBouncer read] --> PG
  API & SW & LW -. /metrics .-> PROM[Prometheus]
```

Luồng chính:

1. Simulator gửi giao dịch vào Nginx. API loại bỏ `is_fraud`, chống trùng theo
   `trans_num`, gắn `trace_id` và đưa job vào Redis `ml_jobs`.
2. Scoring Worker validate dữ liệu, che PII, tính điểm và tạo case.
3. API nhận event từ `case_events`, sau đó đưa yêu cầu tạo brief vào `llm_jobs`.
4. LLM Worker tạo brief có citation; nếu LLM lỗi hoặc timeout thì dùng brief
   rule-based.
5. Analyst xem review queue trên dashboard và thực hiện các thao tác xử lý case.

Các queue dùng at-least-once delivery. Mỗi queue có vùng `ready`, `processing` và
`dead`; job hết visibility timeout sẽ được reaper đưa lại vào queue.

## Yêu cầu

- Docker Desktop có hỗ trợ Docker Compose v2
- Hoặc Python 3.12+ và Redis/PostgreSQL khi chạy service ngoài Docker
- PowerShell, bash hoặc terminal tương đương để chạy các lệnh ví dụ

## Thiết lập và train model

Model baseline đã có trong repository nên có thể chạy demo mà không cần tải
dataset hay train lại. Nếu muốn huấn luyện lại, cài dependency và đặt dữ liệu
Sparkov vào `data\`:

```powershell
git clone https://github.com/vinhomes1311/fraud-copilot.git
Set-Location fraud-copilot
python -m pip install -r requirements/base.txt
# Đặt fraudTrain.csv và fraudTest.csv trong data\
python -m ml_pipeline --config ml_pipeline/config.json
```

Pipeline mặc định dùng CPU, tạo processed data và cập nhật model artifact local.
Dataset và artifact sinh ra không được commit. Chi tiết cấu hình, đánh giá
artifact và so sánh model nằm trong [ml_pipeline/](ml_pipeline/).

**Thay model không cần khởi động lại.** Scoring worker kiểm tra
`data/models/fraud_xgboost.joblib` mỗi `MODEL_RELOAD_INTERVAL_S` giây (mặc định 5) và tự nạp
model mới khi file đổi; log ghi `model_reloaded` kèm version cũ/mới. Pipeline ghi file tạm
rồi đổi tên nên worker không đọc phải file dở dang; nếu file mới hỏng (ví dụ đang chép dở),
worker giữ model cũ và thử lại ở lần kiểm tra sau. Panel drift tự đọc baseline mới từ
`fraud_xgboost.json`. Ngưỡng phân luồng nằm trong DB, nên sau khi đổi model hãy cập nhật ngưỡng
theo `recommended_triage` của model mới trong màn Admin (có hiệu lực sau tối đa 30 giây).

## Dùng LLM online qua API

Brief của ca MEDIUM và HIGH dùng Haiku để chọn checklist. Ứng dụng kiểm tra
nguồn và dựng brief có citation trước khi lưu DB. Sau khi đổi `.env`, chạy
`docker compose up -d llm-worker` để nạp cấu hình mới. Giữ API key trong `.env`
cục bộ. Xem [hướng dẫn Haiku](docs/llm/localhost-haiku.md) để kiểm tra cấu hình
và [tài liệu adapter](docs/llm/api-adapter.md) để xử lý lỗi API.

## Dashboard

Dashboard được serve bởi Analyst API tại `/`. Giao diện được phân theo role:

- **Analyst:** tổng quan case, review queue, lịch sử quyết định và manual review.
- **Risk Lead:** review queue, Risk Analytics, lịch sử quyết định và manual review.
  Các case được chuyển lên nằm trong **Risk Analytics → Escalated Cases**.
- **Admin:** System Monitoring, Fault Injection, quản lý tài khoản, lịch sử đăng nhập và audit log.

Trong **Manual Review**, mục **Reviewed** giữ các case đã tạo từ giao dịch chưa chấm điểm. Analyst và Risk Lead có thể mở lại case để xem hoặc cập nhật mức rủi ro và lý do; các cập nhật được ghi vào audit log.

Để chạy giao dịch mô phỏng, chọn **Run Simulator** trong panel **Cases per Second** của System Monitoring.

Admin xem hiệu năng model, hàng đợi và trạng thái service trong System Monitoring.
Risk Lead xem thêm Data & Score Drift trong Risk Overview.

Trang Review queue hỗ trợ:

- lọc theo risk level và trạng thái;
- xem confidence, trạng thái brief và chi tiết transaction đã che PII;
- đánh giá brief ngay bên dưới: chọn hữu ích hoặc chọn lý do chưa hữu ích, kèm ghi chú tùy chọn;
- thêm note, yêu cầu thêm thông tin, xác nhận simulated hoặc escalate;
- phân loại fraud/an toàn/chưa đủ bằng chứng và chỉnh sửa quyết định đã lưu; mỗi lần chỉnh sửa được thêm vào lịch sử/audit;
- risk lead xử lý case escalated;
- analyst/risk lead yêu cầu tạo lại brief trong giới hạn cấu hình.

Phản hồi brief được lưu theo người đánh giá và phiên bản brief; không bật popup
hay chặn luồng xét duyệt.

## API

API JSON có prefix `/api/v1`. Tài liệu OpenAPI ở <http://localhost:8080/docs>.

### Đăng nhập

```bash
curl -s http://localhost:8080/api/v1/auth/login \
  -H "content-type: application/json" \
  -d "{\"username\":\"analyst1\",\"password\":\"analyst123\"}"
```

Xem [tài khoản demo](#6-đăng-nhập-dashboard) ở phần chạy nhanh.

Tự đăng ký công khai đã tắt. Admin tạo tài khoản, chọn role và đặt mật khẩu ban
đầu trong mục **Accounts**; email là tùy chọn. Tài khoản cần được cấp qua kênh
an toàn. Nếu bật SMTP, người dùng có email có thể tự đặt lại mật khẩu; Google
OAuth chỉ đăng nhập cho tài khoản đã được Admin tạo trước. Cấu hình `SMTP_*`
và `GOOGLE_*` trong `.env`; không đưa secret vào source code.

Lưu `access_token` từ response rồi dùng header `Authorization: Bearer <token>`.
Các mật khẩu trên chỉ dành cho demo; production cần thay bằng user store và
mật khẩu đã hash.

### Các endpoint chính

| Method | Path | Quyền | Mô tả |
|---|---|---|---|
| `POST` | `/api/v1/auth/login` | Public | Đăng nhập, nhận JWT |
| `POST` | `/api/v1/auth/register` | Disabled | Luôn trả HTTP 403; tài khoản do Admin tạo |
| `GET` | `/api/v1/auth/verify` | Public | Xác thực email |
| `POST` | `/api/v1/auth/forgot-password` | Public | Gửi email đặt lại mật khẩu |
| `POST` | `/api/v1/auth/reset-password` | Public | Đặt mật khẩu mới bằng token |
| `GET` | `/api/v1/auth/google` | Public | Bắt đầu Google OAuth |
| `POST` | `/api/v1/transactions` | `X-API-Key` | Queue giao dịch để chấm điểm |
| `GET` | `/api/v1/transactions/{txn_id}/result` | Simulator API key, Analyst, Risk Lead | Lấy kết quả bất đồng bộ |
| `GET` | `/api/v1/cases` | Analyst, Risk Lead | Review queue, High trước |
| `GET` | `/api/v1/cases/analytics/transactions` | Risk Lead | Risk Analytics |
| `GET` | `/api/v1/cases/classifications` | Analyst, Risk Lead | Giao dịch đã được analyst phân loại/chuyển tiếp; hỗ trợ `decision`, `search`, `limit`, `offset` |
| `PUT` | `/api/v1/cases/{case_id}/outcome` | Analyst, Risk Lead | Ghi nhận hoặc phân loại lại gian lận/an toàn/chưa đủ bằng chứng; lưu lịch sử |
| `GET` | `/api/v1/cases/{case_id}` | Analyst, Risk Lead | Chi tiết case và lịch sử thao tác |
| `GET` | `/api/v1/cases/analytics/ml-operations` | Admin | p95 inference latency và throughput từ Prometheus |
| `GET` | `/api/v1/cases/manual-review/queue` | Analyst, Risk Lead | Hàng đợi giao dịch chưa chấm điểm |
| `GET` | `/api/v1/cases/manual-review/history` | Analyst, Risk Lead | Đánh giá thủ công đã lưu |
| `PUT` | `/api/v1/cases/manual-review/history/{case_id}` | Analyst, Risk Lead | Sửa mức rủi ro và lý do đánh giá; ghi audit |
| `POST` | `/api/v1/cases/manual` | Analyst, Risk Lead | Tạo case thủ công cho giao dịch LOW/unscored |
| `POST` | `/api/v1/cases/{case_id}/actions` | Analyst | `NOTE`, `NEEDS_MORE_INFO`, `CONFIRM_SIMULATED`, `ESCALATE` |
| `POST` | `/api/v1/cases/{case_id}/notes` | Analyst, Risk Lead | Thêm note append-only |
| `PUT` | `/api/v1/cases/{case_id}/assign` | Analyst, Risk Lead | Gán hoặc bỏ gán case |
| `POST` | `/api/v1/cases/{case_id}/resolve` | Risk Lead | `CLOSE` hoặc `RETURN` case escalated |
| `POST` | `/api/v1/cases/{case_id}/brief:regenerate` | Analyst, Risk Lead | Tạo lại brief cho case MEDIUM/HIGH; case LOW trả HTTP 409 |
| `PUT` | `/api/v1/cases/{case_id}/brief/feedback` | Analyst, Risk Lead | Lưu/cập nhật đánh giá hữu ích và ghi chú tùy chọn cho brief |
| `GET` / `PUT` | `/api/v1/admin/threshold-config` | Admin | Đọc/cập nhật ngưỡng risk có version |
| `GET` | `/api/v1/admin/queues` | Admin | Độ sâu các queue |
| `GET` / `POST` | `/api/v1/admin/users` | Admin | Tìm tài khoản hoặc tạo user với role và mật khẩu ban đầu |
| `PATCH` | `/api/v1/admin/users/{user_id}/status` | Admin | Khóa/mở khóa tài khoản; token bị khóa mất hiệu lực ngay |
| `GET` | `/api/v1/admin/login-history` | Admin | Lịch sử đăng nhập thành công/thất bại; không lưu IP/UA |
| `GET` | `/api/v1/admin/audit-log` | Risk Lead, Admin | Tìm lịch sử thao tác đã ghi audit |
| `GET` | `/api/v1/monitoring/{services,pipeline,drift,performance}` | Admin | Trạng thái service, pipeline và chất lượng model |
| `GET` / `PUT` / `DELETE` | `/api/v1/admin/fault-injection` | Admin hoặc Simulator API key | Xem, sửa hoặc reset cấu hình tiêm lỗi |
| `GET` | `/healthz` | Public | Health check |
| `GET` | `/metrics` | Internal | Prometheus metrics |

Quyết định analyst được lưu trong trạng thái case, lịch sử thao tác và audit log.
Đánh dấu giao dịch gian lận/an toàn không tự chặn thanh toán hoặc tài khoản.

Ví dụ lấy queue:

```bash
curl -s http://localhost:8080/api/v1/cases \
  -H "Authorization: Bearer YOUR_TOKEN"
```

Ví dụ chuyển case lên risk lead:

```bash
curl -s -X POST http://localhost:8080/api/v1/cases/1/actions \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "content-type: application/json" \
  -d "{\"action\":\"ESCALATE\",\"note\":\"Cần risk lead kiểm tra\"}"
```

## Simulator

Simulator không gửi nhãn `is_fraud` vào API; nhãn được ghi riêng vào file CSV
`data/labels.csv`. Nếu không truyền `--csv`, simulator tự sinh dữ liệu deterministic.

```bash
python -m simulator.replay --url http://localhost:8080 --tps 10 --limit 500
python -m simulator.replay --csv data/fraudTrain.csv --tps 10 \
  --limit 1000 --fault-rate 0.02 --concurrency 100
```

| Option | Mặc định | Ý nghĩa |
|---|---:|---|
| `--url` | `http://localhost:8080` | Base URL của gateway |
| `--csv` | không có | Dataset Sparkov/fraudTrain tương thích |
| `--tps` | `10` | Tốc độ phát giao dịch |
| `--limit` | `500` | Số dòng; `0` là toàn bộ |
| `--fault-rate` | `0` | Tỉ lệ payload bị tiêm lỗi |
| `--concurrency` | `100` | Số request đồng thời tối đa |
| `--labels` | `data/labels.csv` | File lưu nhãn thật |
| `--data-version` | `<tên file>@sha256:<12>` | Nhãn nguồn dữ liệu gửi qua header `X-Data-Version` |
| `--ml-fault-rate` | `0` | Xác suất mỗi lần scoring bị lỗi giả lập (0..1) |
| `--ml-latency-ms` | `0` | Độ trễ giả lập thêm vào bước ML inference |
| `--ml-fault-drain-s` | `5` | Chờ bao lâu sau khi gửi xong mới tắt tiêm lỗi ML |
| `--keep-ml-faults` | tắt | Giữ cấu hình lỗi ML sau khi chạy xong |
| `--history-csv` | không có | CSV lịch sử nạp thẳng vào DB trước khi replay (lặp lại được) |
| `--history-days` | `7` | Số ngày lịch sử nạp trước giao dịch đầu tiên |
| `--db-url` | `DB_WRITE_URL` | DB để nạp lịch sử |

### Nạp sẵn lịch sử thẻ

Lúc train, feature lịch sử (`trans_count_7d`, `time_since_last_trans_sec`, …) tính
trên toàn bộ quá khứ của thẻ. Replay vào DB trống thì mọi thẻ trông như thẻ mới
và tỉ lệ review tăng vọt. `--history-csv` ghi vào bảng `transactions` mọi giao
dịch trong 7 ngày trước giao dịch đầu tiên, cộng giao dịch gần nhất trước đó của
mỗi thẻ. Các dòng này không được chấm điểm và không tạo case
(`trace_id = history-preload`, `data_version = history:<file>`).

```bash
python -m simulator.replay --csv data/fraudTest.csv --limit 2000 \
  --history-csv data/fraudTrain.csv --history-csv data/fraudTest.csv
# hoặc nạp riêng, không replay:
python -m simulator.history --history-csv data/fraudTrain.csv --history-csv data/fraudTest.csv \
  --replay-csv data/fraudTest.csv
```

Việc nạp chạy trên máy host và ghi thẳng vào Postgres (mặc định qua
`localhost:6432`), nên `PII_SALT` phải giống của scoring-worker để mã thẻ khớp nhau.

Simulator trên web (nút **Run Simulator**) tự làm việc này: khi Analyst API khởi
động, nếu DB chưa có lịch sử trước dòng đầu của `fraudTest.csv` (21/6/2020) thì nạp
7 ngày cuối của `fraudTrain.csv` (khoảng 20.000 dòng, mất khoảng 30–40 giây). Replay
từ đầu chờ nạp xong mới gửi lô đầu tiên; ô tốc độ hiện "Loading 7 days of card
history…". Nút Reset không xoá các dòng lịch sử này.

### Nhãn thật về trễ

Nhãn `is_fraud` không bao giờ đi cùng giao dịch. Để đo chất lượng phát hiện lúc
chạy, simulator gửi nhãn **sau** một độ trễ tới `POST /api/v1/labels` (API key
simulator hoặc admin). Nhãn được lưu ở bảng riêng `ground_truth_labels`; scoring,
LLM và màn hình case không đọc bảng này (có test kiểm tra).

```bash
# Nhãn của mỗi giao dịch về sau 30 giây
python -m simulator.replay --csv data/fraudTest.csv --limit 2000 --label-delay-s 30
# Hoặc gửi cả file nhãn sau khi replay xong (nhãn về rất trễ)
python -m simulator.labels --labels data/labels.csv
```

Trên web, panel "Online Detection · Delayed Labels" trong System Monitoring có nút **Send
labels · 100 oldest frauds** (`POST /api/v1/demo/labels`). Mỗi lần bấm, hệ thống
lấy nhãn thật trong `fraudTest.csv` cho các giao dịch của simulator trên web đã
được chấm điểm mà chưa có nhãn, **cũ nhất trước** theo thời gian giao dịch, cho tới
khi đủ 100 gian lận. Giao dịch hợp lệ trong cùng khoảng đó cũng nhận nhãn, nếu
không thì không đếm được báo nhầm. Với tỉ lệ gian lận khoảng 0.4%, 100 gian lận
ứng với khoảng 25.000 giao dịch; nếu chưa đủ thì gán nhãn hết phần đang chờ.
Nút Reset xoá luôn nhãn của giao dịch simulator.

`GET /api/v1/monitoring/performance?window=50000` (Admin) lấy tối đa 50.000 giao dịch đã
có nhãn được chấm gần nhất (nhãn thường về giao dịch cũ trước, nên không xét giao
dịch mới nhất) và trả về recall/precision của nhóm Medium+High, số gian lận bị
xếp Low, tỉ lệ đã có nhãn và độ trễ nhãn (p50/p95). Giao dịch chưa có nhãn được
đếm là `pending`, không bị đoán. Recall chỉ được đánh giá khi cửa sổ có ít nhất 20 gian
lận đã có nhãn; dưới `ONLINE_RECALL_TARGET` (mặc định 0.9) thì trạng thái là
`below_target` và cảnh báo Prometheus `FraudOnlineRecallLow` bật. Dashboard có
panel "Online Detection · Delayed Labels".

### Tiêm lỗi dịch vụ ML

`--fault-rate` làm hỏng **dữ liệu đầu vào**; `--ml-fault-rate`/`--ml-latency-ms`
làm **dịch vụ ML** chậm hoặc lỗi thật sự trong scoring worker:

```bash
# 50% lần scoring lỗi + thêm 300 ms vào inference, tự tắt khi chạy xong
python -m simulator.replay --csv data/fraudTest.csv --limit 300 --ml-fault-rate 0.5 --ml-latency-ms 300
# Độ trễ vượt ML_JOB_TIMEOUT_S (mặc định 2 s) -> job timeout và retry
python -m simulator.replay --csv data/fraudTest.csv --limit 50 --ml-latency-ms 2500
```

- Mỗi lần thử bị lỗi được retry; sau `ML_MAX_ATTEMPTS` lần, giao dịch thành
  `MANUAL_FALLBACK_UNSCORED` với lý do `_system` trong `unscored_queue`,
  **không bao giờ** bị gán Low.
- Độ trễ giả lập được tính vào `latency_ms` và p95 trên dashboard.
- Cấu hình nằm trong Redis (`fault_injection:ml`) nên mọi replica scoring worker
  đổi cùng lúc (cache `FAULT_CACHE_TTL_S` = 2 s). Có thể gọi trực tiếp API bằng
  simulator key hoặc JWT admin:
  `GET|PUT|DELETE /api/v1/admin/fault-injection`, body
  `{"ml_failure_rate": 0.5, "ml_latency_ms": 300}`. Mỗi lần đổi đều ghi `audit_log`.
- Giá trị mặc định lấy từ `ML_FAULT_RATE`, `ML_FAULT_LATENCY_MS`;
  `FAULT_INJECTION_ENABLED=false` khóa hẳn tính năng (API trả 403).
- Metric `fraud_injected_faults_total{kind="failure|latency"}` chỉ đếm lỗi giả lập.

### Truy vết nguồn dữ liệu (FR-08)

Mỗi giao dịch lưu `transactions.data_version` (ví dụ
`fraudTest.csv@sha256:1a2b3c4d5e6f`) từ header `X-Data-Version`; nút simulator
trên dashboard dùng hash của `data/fraudTest.csv`. Brief lưu
`case_briefs.playbook_version` (`<document_id>@<version>#sha256:<12>`) cùng
`model_name` và `prompt_version`. Cả hai hiện trong mục **Model details** của
case, cùng `model_version`, `threshold_config_version` và `trace_id`.
Schema database được cập nhật khi API khởi động; các migration tương ứng nằm
trong [`db/migrations/`](db/migrations/).

## Cấu hình

Compose đã cung cấp các giá trị mặc định phù hợp cho local development. Production
cần thay tối thiểu `JWT_SECRET`, `SIMULATOR_API_KEY`, `PII_SALT` và thông tin
PostgreSQL bằng secret manager hoặc environment injection.

| Biến | Mục đích |
|---|---|
| `REDIS_URL`, `DB_WRITE_URL`, `DB_READ_URL` | Kết nối Redis/PostgreSQL |
| `JWT_SECRET`, `SIMULATOR_API_KEY`, `PII_SALT` | Xác thực và che định danh |
| `LLM_PROVIDER` | Chọn `stub`, `ollama` hoặc `api` |
| `LLM_API_KEY`, `LLM_API_MODEL` | Cấu hình provider API |
| `LLM_CONCURRENCY`, `LLM_JOB_TIMEOUT_S`, `LLM_MAX_ATTEMPTS` | Giới hạn xử lý brief |
| `FAULT_INJECTION_ENABLED`, `ML_FAULT_RATE`, `ML_FAULT_LATENCY_MS` | Cấu hình mô phỏng lỗi ML |
| `DRIFT_MONITOR_INTERVAL_S` | Chu kỳ cập nhật drift |
| `MODEL_RELOAD_INTERVAL_S` | Chu kỳ worker kiểm tra file model để tự nạp lại (0 = tắt) |

Giá trị mặc định và các tùy chọn khác xem [`.env.example`](.env.example).

Để thử circuit breaker và fallback:

```bash
LLM_PROVIDER=stub LLM_STUB_FAIL_RATE=0.5 docker compose up -d --build
```

## Observability

- `GET /livez`: kiểm tra tiến trình API còn hoạt động; `GET /readyz` (và alias `/healthz`) xác nhận API truy cập được PostgreSQL và Redis.
- Prometheus scrape Analyst API tại `/metrics/`.
- Worker expose metrics ở `METRICS_PORT` (`9101` cho scoring, `9102` cho LLM).
- Trang Admin System Monitoring trong ứng dụng để xem nhanh trạng thái API, scoring/LLM worker, PostgreSQL, Redis, Prometheus, hàng đợi, drift và xu hướng inference p95/RPS. Prometheus cảnh báo khi API/worker mất scrape hoặc API không kết nối được PostgreSQL/Redis.
- Analyst và Risk Lead có Risk Overview, Review Queue, Risk Analytics, Decision History và Manual Review. Risk Analytics của Analyst là mọi case High/Medium chưa có quyết định; của Risk Lead chỉ gồm case Analyst đã escalate. Risk Lead xem thêm Data & Score Drift ở Risk Overview. Audit Log, biểu đồ vận hành và monitoring chỉ dành cho Admin.
- `X-Request-Id` được truyền thành `trace_id` qua queue, log và audit record.
- Redis queue có thống kê `ready`, `processing`, `dead` qua endpoint admin.

Prometheus mở tại <http://localhost:9090> khi chạy Compose; cổng chỉ bind vào localhost.

### Giám sát drift (FR-10)

Khi train, pipeline lưu `drift_baseline` vào `data/models/fraud_xgboost.json`:
phân bố của 16 feature (quantile 10 bin, bin riêng cho giá trị thiếu, category
theo tỉ lệ) và của xác suất đã calibrate trên **validation split**, cộng tỉ lệ
review kỳ vọng. Các trường lịch (tháng, ngày, thứ, cuối tuần) và `merchant` không
được giám sát vì cửa sổ ngắn luôn chỉ chứa vài ngày.

- `GET /api/v1/monitoring/drift?window=5000` (Admin) so sánh
  `window` kết quả scoring mới nhất với baseline bằng PSI:
  `< 0.10` ổn định, `0.10–0.25` lệch vừa, `≥ 0.25` lệch đáng kể (cần ≥ 200 dòng
  **và** cửa sổ phủ ≥ 24 giờ thời gian giao dịch). Baseline trải đủ 24 giờ, nên vài giờ đầu
  của một lần replay (bắt đầu lúc nửa đêm) luôn lệch mạnh ở giờ giao dịch và category dù dữ
  liệu không đổi: 2.000 giao dịch đầu chỉ phủ vài giờ đêm và cho PSI giờ ≈ 2,5. Độ phủ tính
  giữa phân vị 5% và 95% của `txn_time` để vài giao dịch thử tay không kéo giãn nó; khi chưa
  đủ, response trả `coverage.sufficient = false`, mọi trạng thái là `insufficient_data` và
  giao diện ghi rõ cửa sổ mới phủ bao nhiêu giờ.
  Phân bố score và tỉ lệ review chỉ dùng các dòng của đúng `model_version` đó.
  Response có thêm chất lượng dữ liệu: tỉ lệ unscored và lỗi theo trường.
- Admin **System Monitoring** có panel *Data & Score Drift* (làm mới mỗi phút).
- Analyst API cập nhật `fraud_feature_psi{feature}`, `fraud_score_psi`,
  `fraud_drift_alert`, `fraud_unscored_rate` mỗi `DRIFT_MONITOR_INTERVAL_S`;
  [`prometheus/alerts.yml`](prometheus/alerts.yml) cảnh báo khi PSI ≥ 0.25,
  unscored > 5% hoặc p95 scoring > 500 ms.
- Model cũ chưa có baseline: `python -m ml_pipeline.drift` thêm baseline vào
  artifact hiện tại mà không train lại.

Lưu ý: khi replay trên DB trống, mỗi thẻ chưa có lịch sử nên các feature
`trans_count_*`, `avg_amt_7d`... sẽ báo lệch mạnh lúc đầu. Đó là train/serve
skew thật (model train với lịch sử đầy đủ), không phải lỗi của bộ giám sát.

## Test và benchmark

```bash
python -m pytest -q
```

Integration test cần PostgreSQL/Redis dùng riêng qua `FRAUD_TEST_DB_URL` và
`FRAUD_TEST_REDIS_URL`; nếu thiếu, các test này sẽ skip. CI tự chạy test, build
Docker và kiểm tra chất lượng model trong [workflow](.github/workflows/ci.yml).
Quy trình benchmark model/LLM xem [docs/benchmarks/README.md](docs/benchmarks/README.md);
`--live` mới gọi model thật.

## Cơ chế xử lý lỗi

- Giao dịch trùng trong một giờ trả `200 DUPLICATE`.
- ML queue đầy trả `429` kèm `Retry-After`.
- Job ML lỗi quá số lần thử được đưa vào manual fallback.
- Job LLM timeout được đánh dấu `FAILED_TIMEOUT` và tạo brief rule-based.
- Job đang xử lý nhưng worker chết sẽ được requeue bởi visibility-timeout reaper.
- Các handler được thiết kế idempotent để an toàn với at-least-once delivery.
- Giao dịch và brief không đưa nhãn `is_fraud` vào luồng suy luận; transaction
  hiển thị cho analyst đã được che PII.

Khi một service sập (mọi service đều `restart: unless-stopped`, Docker tự bật lại
khi tiến trình chết; đo thực tế: analyst-api trở lại sau ~2 s, Prometheus sau vài giây):

| Service sập | Ảnh hưởng | Không bị ảnh hưởng | Phát hiện |
|---|---|---|---|
| Analyst API | Nginx trả 502: dashboard và nhận giao dịch dừng; simulator web dừng (chạy trong API); `case_events` dồn trong Redis nên case/brief mới tạo trễ | Worker vẫn chấm hết job đã trong hàng đợi; job và event nằm an toàn trong Redis, API lên lại thì xử lý tiếp | Healthcheck `/readyz`; cảnh báo `FraudAnalystApiUnavailable` sau 1 phút |
| Prometheus | System Health báo Prometheus *down*, trạng thái worker *unknown*; biểu đồ latency/throughput 503; không có metric và cảnh báo trong lúc sập | Chấm điểm, case, brief, drift (đọc từ DB) vẫn chạy bình thường | Chính System Health; metric lưu trong volume `promdata` nên lịch sử không mất |

Docker chỉ tự bật lại khi tiến trình *thoát*. Tiến trình treo (còn sống nhưng không trả
lời) bị healthcheck đánh dấu `unhealthy` nhưng Compose không tự khởi động lại; cần
`docker compose restart <service>` hoặc một orchestrator (Kubernetes) để tự xử lý.

## Sao lưu và khôi phục

Hai service chạy cùng stack và sao lưu định kỳ ra thư mục `backups/` trên máy host
(không commit). Mỗi file ghi ra `.tmp` rồi mới đổi tên, nên file dở dang không bao giờ
trông như backup hợp lệ; chỉ giữ `BACKUP_KEEP` bản mới nhất.

| Service | Cách sao lưu | File |
|---|---|---|
| `postgres-backup` | `pg_dump -Fc` (nén, khôi phục từng bảng được) | `backups/postgres/fraud-<UTC>.dump` |
| `redis-backup` | `redis-cli --rdb`: snapshot nhất quán của hàng đợi, trạng thái simulator, khóa chống trùng | `backups/redis/redis-<UTC>.rdb` |

`BACKUP_INTERVAL_S` (mặc định 3600, tính từ lúc bắt đầu lần này đến lúc bắt đầu lần sau) và `BACKUP_KEEP` (mặc định 24) chỉnh trong `.env`. Khi demo có thể đặt 30 s; lưu ý `pg_dump` khoảng 44 MB mất ~30 s trên laptop, nên ở mức này PostgreSQL được sao lưu gần như liên tục.
Redis lưu trong volume `redisdata` (kèm AOF) nên hàng đợi còn nguyên sau
`docker compose down`/`up`; backup dùng khi volume hỏng hoặc cần quay về thời điểm cũ.

Sao lưu ngay một bản:

```powershell
docker compose run --rm --no-deps --entrypoint sh postgres-backup /ops/backup.sh postgres once
docker compose run --rm --no-deps --entrypoint sh redis-backup /ops/backup.sh redis once
```

Khôi phục PostgreSQL (dừng các service ghi DB trước):

```powershell
docker compose stop analyst-api scoring-worker llm-worker
docker compose run --rm --no-deps --entrypoint sh postgres-backup /ops/restore.sh postgres /backups/postgres/<file>.dump
docker compose up -d
```

Khôi phục Redis (script từ chối chạy nếu Redis còn đang chạy):

```powershell
docker compose stop redis
docker compose run --rm --no-deps --entrypoint sh redis-backup /ops/restore.sh redis /backups/redis/<file>.rdb
docker compose up -d
```

Lưu ý: khi bật AOF, Redis 7 bỏ qua `dump.rdb` và khởi động rỗng, nên script nạp snapshot
với AOF tắt rồi bật AOF để Redis ghi lại AOF từ dữ liệu vừa nạp. Cả hai quy trình đã được
kiểm tra: khôi phục PostgreSQL vào một database tạm khớp số dòng với bản gốc, khôi phục
Redis vào một volume tạm cho đủ số key sau khi khởi động lại bình thường.

Giới hạn: backup nằm trên cùng máy với dữ liệu, nên không chống được hỏng ổ đĩa hay mất
máy; khi triển khai thật cần chép `backups/` ra nơi khác (object storage) và dùng
replica (streaming replication cho PostgreSQL, Sentinel cho Redis) để chịu lỗi không gián đoạn.

## Cấu trúc thư mục

```text
analyst_api/       API, auth, case actions, admin và event consumer
fraud_common/      config, DB, schema, queue, metrics, resilience
scoring_worker/    validation, PII masking, feature và scoring pipeline
llm_worker/        RAG, grounding, LLM client và brief worker
simulator/         replay dataset hoặc dữ liệu tổng hợp
db/                PostgreSQL schema khởi tạo
nginx/             gateway và routing
prometheus/        Prometheus scrape config
static/            dashboard frontend và media
docs/llm/          hướng dẫn LLM local, demo và API tùy chọn
docs/benchmarks/   quy trình benchmark, kiến trúc và reference
docs/playbooks/    giải thích playbook, dataset và điều kiện áp dụng
docs/examples/     notebook thử nghiệm và demo tĩnh Hugging Face
benchmarks/        script benchmark; fixtures/ và config/ được version
knowledge/         playbook đang dùng khi chạy worker
reports/           baseline CI và report local được Git ignore
tests/             test được chia theo các job CI: unit_integration, ml_evaluation, e2e_smoke
```
## Tổ chức tài liệu và dữ liệu local

Xem [mục lục tài liệu](docs/README.md) và [cấu trúc benchmark](benchmarks/README.md).
Fixture/config benchmark được version để tái lập kiểm thử. Dataset, model mới,
kết quả benchmark, report sinh ra, cache và cấu hình VS Code cá nhân được bỏ qua
bởi `.gitignore`. File baseline đang được CI sử dụng vẫn được giữ trong Git.
