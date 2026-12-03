# Báo cáo kiểm thử độ tin cậy và khả năng vận hành

- **Ngày kiểm thử:** 02-12-2026
- **Mục tiêu:** Kiểm tra monitoring, khả năng tái lập, log lỗi và khả năng khôi phục khi dịch vụ gặp sự cố.
- **Phạm vi:** Chỉ gồm quan sát và kiểm thử bắt đầu sau khi reset PostgreSQL/Redis ngày 02-12-2026, trên Docker Compose cục bộ Windows. Không sử dụng dữ liệu/kết quả trước mốc reset.

## 1. Kết luận điều hành

Sau khi reset volume PostgreSQL và Redis, tôi xác nhận các bảng nghiệp vụ trống, queue không có job và bốn target ứng dụng trong Prometheus có `up=1`. PostgreSQL và Redis báo healthy.

Tôi dừng rồi khởi động lại `llm-worker`: Prometheus chuyển target xuống `0`, sau đó trở lại `1`; API vẫn trả health `ok` khi worker dừng. Cấu hình có `restart: unless-stopped` cho các service chính và healthcheck cho PostgreSQL/Redis, nhưng không có cơ chế rollback phiên bản khi deploy lỗi. Alert cho service-down và DLQ chưa được cấu hình; health endpoint không phản ánh tình trạng worker.

Restart PostgreSQL và Redis khi queue trống khôi phục thành công. Khi Redis restart, consumer ghi lỗi kết nối/DNS vào log. Vì queue trống, bài thử **không chứng minh** job đang chờ/đang xử lý được hoàn tất an toàn sau outage.

Kiểm tra tiếp theo phát hiện simulator có thể báo đang chạy nhưng không phát sinh giao dịch: Redis lưu `running=1`, `tps=40`, trong khi cursor không đổi và database/queue vẫn trống. Sau khi restart API và khởi động simulator lại qua UI, hệ thống đã ghi nhận 3.320 giao dịch, 3.320 scoring results và 3.320 cases trong khoảng 84 giây; 406 case HIGH/MEDIUM có brief `READY`. Simulator hiện dừng ở offset `3320`, queue LLM rỗng. Kết quả này chứng minh một lượt chạy live sau restart hoạt động, nhưng không chứng minh simulator tự phục hồi sau Redis outage; lỗi tự phục hồi vẫn chưa được sửa.

Tôi chưa có manifest/commit chuẩn của nhóm để đối chiếu phiên bản. Migration-chain test chạy trên PostgreSQL 16 dùng riêng và đạt **1 passed**. Profile tải end-to-end cô lập nhận đủ 3.000 giao dịch, hoàn tất scoring/case và drain queue. Tôi chưa xác minh alert tới kênh nhận thông báo, rollback deploy lỗi hoặc phục hồi job đang xử lý.

## 2. Phạm vi và bảo toàn dữ liệu

- Nhánh/commit: `main`, `16e210e61c6b48d9fad51d2184edbc0af756ade1`.
- Tôi reset PostgreSQL volume và trạng thái Redis, sau đó dựng stack bằng cấu hình Compose hiện có. Source không được chỉnh trong các kiểm thử này.
- `docker-compose.yml` có thay đổi cục bộ tại thời điểm kiểm tra; các kết quả phản ánh cấu hình đó.
- Stack tải `fraud-loadtest` dùng PostgreSQL/Redis riêng, sau kiểm thử đã dừng và xóa volume riêng.

## 3. Baseline sau khi dựng sạch

### Dữ liệu

Snapshot ngay sau khi dựng lại và restart PostgreSQL/Redis, trước lượt simulator live được mô tả ở mục 4:

| Bảng | Số dòng |
|---|---:|
| `transactions` | 0 |
| `scoring_results` | 0 |
| `cases` | 0 |
| `case_briefs` | 0 |
| `audit_log` | 0 |
| `users` | 4 |

Các hàng đợi `ml_jobs`, `case_events`, `llm_jobs` đều có `ready=0`, `processing=0`; `llm_jobs:dead=0`. Redis còn hash `demo:simulator:state`, không phải một job trong các queue trên.

### Dịch vụ và monitoring

- Tất cả service trong `docker compose ps` ở trạng thái `Up`; PostgreSQL và Redis có trạng thái `healthy`.
- Prometheus trả `up=1` cho `analyst-api`, `model-service`, `scoring-worker`, `llm-worker`.
- `GET /healthz` trả `{"status":"ok"}`. Mã nguồn hiện tại chỉ ping Redis; đây không phải readiness check đầy đủ cho PostgreSQL, scoring worker hay LLM worker.
- Bốn alert rule đã cấu hình: feature PSI drift, score PSI drift, unscored rate trên 5%, scoring p95 trên 500 ms. Không tìm thấy rule cho service-down hoặc DLQ growth trong `prometheus/alerts.yml`.
- Port Prometheus 9090 không publish ra host trong cấu hình Compose hiện tại; truy vấn nội bộ từ container ứng dụng hoạt động.

## 4. Thử nghiệm sự cố và khôi phục

| Thử nghiệm | Kết quả quan sát | Giới hạn |
|---|---|---|
| Dừng `llm-worker` | Sau 20 giây, Prometheus trả `up=0`. API `/healthz` vẫn trả `ok`. | Không có alert service-down được cấu hình; health API không phát hiện worker dừng. |
| Khởi động lại `llm-worker` | Container lên lại, log báo provider được cấu hình và worker sẵn sàng; Prometheus trả `up=1` sau lần kiểm tra tiếp theo (15 giây sau khi start). | Không gửi job LLM mới; không đo thời gian xử lý job end-to-end. |
| Restart PostgreSQL và Redis đồng thời khi queue trống | PostgreSQL trở lại `healthy`, Redis trả `PONG`, API health trả `ok`; các bảng nghiệp vụ vẫn trống. | Không thử mất kết nối khi đang có transaction hoặc job đang xử lý. |
| Quan sát ứng dụng khi Redis restart | API và LLM worker ghi stack trace cho `Connection reset` và lỗi DNS tạm thời khi Redis bị restart. | Dịch vụ ổn định sau restart, nhưng không có job thử nghiệm để xác nhận consumer tiếp tục xử lý; không kết luận về exactly-once hoặc phục hồi job đang chạy. |
| Simulator sau Redis restart | UI/API ghi nhận simulator `running=1`, `tps=40`, nhưng cursor đứng ở `16840`; số giao dịch, scoring results, cases và queue đều bằng 0. Dataset có 555.719 dòng và đọc được batch 40 dòng tại offset này. | Cờ trạng thái không chứng minh producer đang chạy. |
| Restart riêng `analyst-api` để điều tra simulator | Sau restart, Redis ghi `running=0`, cursor vẫn `16840`, database vẫn trống. | Chưa xác minh thao tác Run sau restart có phát sinh giao dịch; đây không phải bằng chứng đã sửa lỗi. |
| Khởi động simulator lại qua UI sau restart API | API log ghi nhận POST điều khiển simulator lúc 14:47:03Z và 14:48:27Z. Ở TPS 40, database ghi 3.320 transactions, 3.320 scoring results và 3.320 cases; gồm 40 HIGH, 366 MEDIUM, 2.914 LOW. Có 406 briefs `READY`; metadata ghi model `claude-haiku-5-5`, prompt `grounded-kaggle-sparkov-v29-selection-en`. Cuối lượt chạy, `running=0`, `offset=3320`; queue LLM ready/processing/dead đều bằng 0. | Đây là lượt chạy qua UI, không phải pytest. Chỉ kiểm tra một đoạn dataset; không chứng minh toàn bộ dataset hoặc tự phục hồi sau outage. |

Log giúp nhìn thấy lỗi kết nối Redis, nhưng hiện tượng log stack trace không tự thay thế alert, dashboard hoặc quy trình xử lý sự cố. Cần xác minh thêm hành vi consumer/reaper với job kiểm thử trên môi trường dùng riêng trước khi tuyên bố queue recovery đã được kiểm chứng.

### Deploy lỗi, crash và fallback

Compose đặt `restart: unless-stopped` cho API, worker, model service, Redis, PostgreSQL, PgBouncer và Nginx; PostgreSQL/Redis có healthcheck. API/worker phụ thuộc trạng thái healthy của PostgreSQL/Redis khi khởi động. Cấu hình này hỗ trợ khởi động lại container sau process exit và kiểm tra một số dependency, nhưng không phải rollback image/config về phiên bản trước.

Trong phạm vi kiểm tra sau reset, tôi đã chủ động dừng/khởi động `llm-worker` và restart PostgreSQL/Redis; chưa kill process để xác minh chính sách tự restart, chưa deploy image lỗi, chưa thử rollback, và chưa fault-inject khi có job đang chạy. Vì vậy chưa có bằng chứng thực nghiệm về fallback/rollback khi một lần deploy lỗi hoặc về việc job được bảo toàn qua crash. Các log lỗi Redis được xem từ log container; retention, tập trung log và cảnh báo tới người nhận chưa được kiểm chứng.

### Phát hiện chưa khắc phục: simulator không tự phục hồi

`run_simulator` được khởi chạy như một asyncio task trong lifespan của Analyst API. Logic hiện tại có thể để lỗi Redis xảy ra ngoài vùng xử lý lỗi theo batch làm task kết thúc; đây là giả thuyết phù hợp với việc cờ Redis còn báo `running=1` nhưng cursor không tiến sau Redis restart. Tuy nhiên, không có traceback trực tiếp từ `run_simulator`, nên chưa thể khẳng định đây là nguyên nhân gốc duy nhất.

Ngay sau restart API, simulator vẫn dừng và chưa có dữ liệu. Sau đó có một lượt khởi động/dừng qua UI; lượt này đã tạo dữ liệu như ghi ở bảng trên. Vì vậy:

- Có bằng chứng simulator chạy lại được sau khi API được restart và được khởi động lại thủ công.
- Chưa có bằng chứng simulator tự phục hồi khi Redis restart mà không cần restart API/khởi động lại từ UI.
- Chưa có thay đổi source code cho lỗi này.
- Cần thêm cơ chế giám sát/liveness cho producer task và bắt lỗi kết nối Redis ở vòng ngoài để task có thể retry hoặc báo trạng thái lỗi rõ ràng.
- Cần kiểm thử fault injection Redis outage trong môi trường có kiểm soát rồi xác nhận simulator tiếp tục tăng cursor, queue có job, và giao dịch/case xuất hiện trước khi đóng phát hiện này.

## 5. Phiên bản và khả năng tái lập

| Thành phần | Phiên bản/giá trị quan sát |
|---|---|
| Git | `16e210e61c6b48d9fad51d2184edbc0af756ade1` |
| Docker Engine | 29.8.2 |
| Docker Compose | 5.6.0 |
| Python trên máy host | 3.14.6 |
| Python trong app/worker containers | 3.12.16 |
| PostgreSQL | 16.15 |
| Redis | 7.4.12 |
| Prometheus | 2.55.1 |
| Nginx | 1.27-alpine |
| LLM runtime trong worker | provider `api`, retriever `playbook`, mode `grounded_selection`, model `claude-haiku-5-5` |

Khác biệt Python host/container được xác nhận. Chưa có manifest hoặc commit baseline của nhóm để xác định khác biệt này có nằm ngoài dự kiến hay không; vì vậy bảng trên mô tả môi trường được kiểm tra, chưa phải kết luận về mức độ tương đồng giữa hai môi trường.

### Migration và schema

- Database sạch khởi tạo thành công từ `db/init.sql`.
- Có các file `db/migrations/001` đến `004`; tìm kiếm startup và schema hiện tại không thấy migration runner tự động hoặc bảng theo dõi phiên bản migration.
- API startup có thực hiện DDL runtime và seed demo users; database mới có 4 users.
- Vì vậy, không nên xem việc dựng mới thành công là bằng chứng migration chain chạy đúng trên database nâng cấp.

## 6. Kiểm thử tự động

Lệnh chạy trong lượt kiểm thử này:

```powershell
python -m pytest -q tests/unit_integration/test_brief_processor.py tests/unit_integration/test_database_migrations.py
```

Kết quả: **8 passed, 1 skipped, 4 subtests passed**. Migration test bị skip vì chưa đặt `FRAUD_TEST_DB_URL` trỏ tới PostgreSQL dùng riêng. Có một cảnh báo deprecation từ plugin AnyIO/Pytest; không làm test thất bại.

### Migration-chain test trên PostgreSQL dùng riêng

Sau lượt chạy bị skip ở trên, tạo một PostgreSQL 16 disposable, chỉ publish trên loopback `127.0.0.1:15432`, rồi đặt `FRAUD_TEST_DB_URL` cho riêng tiến trình pytest:

```powershell
python -m pytest -q tests/unit_integration/test_database_migrations.py
```

Kết quả: **1 passed**, một cảnh báo deprecation, 3.47 giây. Test xác nhận migration `001`–`004` theo thứ tự, chạy lặp được trong schema dùng riêng, các cột traceability hiện diện và threshold mặc định đúng. PostgreSQL dùng thử đã được dừng/xóa; cổng 15432 đóng. Database project không được dùng cho bài test này.

### Bổ sung: kiểm thử nhiều tình huống offline

Sau khi phát hiện simulator không phát dữ liệu live, chạy thêm nhóm test mock:

```powershell
$env:LLM_API_BRIEF_MODE = 'explained'
python -m pytest -q tests/unit_integration/test_demo_simulator.py tests/unit_integration/test_scoring_review.py tests/unit_integration/test_brief_processor.py tests/unit_integration/test_brief_renderer.py tests/unit_integration/test_explained_brief.py tests/unit_integration/test_brief_pipeline_integration.py
```

Kết quả: **46 passed, 1 skipped, 4 subtests passed**. Bao phủ state/start/stop và batch runner của simulator, retry đọc dữ liệu, ba mức risk LOW/MEDIUM/HIGH, cùng brief success/retry/fallback và renderer. Đây là kiểm thử mock, không ghi vào DB/Redis đang chạy. Pipeline integration bị skip vì không cấu hình PostgreSQL/Redis disposable (`FRAUD_TEST_DB_URL`, `FRAUD_TEST_REDIS_URL`).

Lượt chạy đầu không đặt override có hai test legacy thất bại vì host đang chọn `grounded_selection`, trong khi hai test đó dùng contract `explained`. Chạy lại với `LLM_API_BRIEF_MODE=explained` chỉ trong tiến trình pytest thì pass; không sửa `.env` hay cấu hình Docker. Một cảnh báo deprecation AnyIO/Pytest vẫn xuất hiện.

### Bổ sung: tải end-to-end trên stack cô lập

Để không đưa tải vào database/Redis của project chính, tôi dựng stack Compose riêng `fraud-loadtest` với PostgreSQL/Redis riêng và `LLM_PROVIDER=stub`. Dùng `simulator.replay` gửi dữ liệu synthetic cố định seed 42 qua gateway tới API:

| Thông số/kết quả | Giá trị |
|---|---:|
| Số giao dịch gửi | 3.000 |
| TPS yêu cầu / concurrency | 40 / 100 |
| HTTP phản hồi | 3.000 `202`, không có phản hồi lỗi |
| Thời gian gửi | 76,18 giây (xấp xỉ 39,4 request/giây) |
| Transactions / scoring results / cases sau drain | 3.000 / 3.000 / 3.000 |
| Risk level | 127 HIGH, 243 MEDIUM, 2.630 LOW |
| Brief | 370 `READY`, 0 trạng thái khác |
| `scoring_results.latency_ms` p50 / p95 / max | 136,51 / 331,02 / 1.017,93 ms |
| Queue cuối bài test | `ml_jobs`, `case_events`, `llm_jobs`: ready=0, processing=0 |
| Health | API `/healthz` trả `ok`; các service trong stack còn running, PostgreSQL/Redis healthy |

Đây là một profile tải duy nhất với đầu vào synthetic và LLM stub, không phải soak test, ramp test hay fault-injection. P95 ở đây là percentile của `scoring_results.latency_ms`, không phải end-to-end HTTP latency; max vượt 1 giây. Kết quả chứng minh đường ingest → queue → scoring/case → brief stub đã xử lý hết batch trong stack cô lập, nhưng không chứng minh độ bền dưới tải kéo dài hoặc hành vi khi dependency lỗi. Stack và volume dùng riêng đã được dọn sau khi thu thập kết quả; database project chính không dùng cho bài tải này.

## 7. Khoảng trống và hành động đề xuất

Các bước cần làm tiếp để hoàn thiện kiểm chứng:

1. **Alerting:** bổ sung rule và quy trình thông báo cho target `up==0`, DLQ tăng, queue age/processing timeout; xác minh cảnh báo thực sự tới đúng kênh nhận cảnh báo.
2. **Health/readiness:** tách liveness và readiness; readiness nên phản ánh các dependency bắt buộc và trạng thái consumer quan trọng thay vì chỉ Redis ping.
3. **Deployment/restart:** ghi quy trình khởi động lại và rollback thủ công về image/config trước; sau đó thử riêng process crash, deploy image lỗi và xác nhận service/queue phục hồi. Compose hiện có restart policy nhưng chưa có rollback tự động và chưa được fault-test.
4. **Queue recovery:** trong môi trường thử nghiệm riêng, đưa job vào queue rồi restart Redis/worker ở các pha có kiểm soát; xác minh số lần xử lý, reaper, dead-letter và job không bị mất.
5. **Migration:** migration-chain test đã pass trên PostgreSQL disposable. Cần ghi rõ quy trình upgrade database hiện hữu và quyết định về migration runner/ledger; dựng database mới không chứng minh migration tự chạy khi deploy.
6. **Reproducibility:** lưu commit, image/runtime versions, model ID, prompt/playbook version, cấu hình và seed data; đối chiếu với manifest chuẩn của nhóm khi có.
7. **Simulator producer:** kiểm thử khả năng tự phục hồi sau Redis outage; xác nhận cursor, queue và DB cùng tiến triển. Đây là phát hiện đang mở, chưa sửa trong lượt kiểm tra.
8. **Load test:** profile 3.000 giao dịch đã pass trên stack cô lập; có thể bổ sung ramp/soak và fault injection, đo end-to-end p95/p99, queue lag, lỗi và thời gian phục hồi. Bài hiện tại không bao gồm outage hoặc gửi alert.

## 8. Kết luận

Từ mốc reset, tôi đã xác nhận baseline sạch, kiểm tra Prometheus khi `llm-worker` dừng/khởi động, restart PostgreSQL/Redis, quan sát log lỗi Redis, chạy migration-chain test, bộ test offline và một profile tải end-to-end cô lập. Monitoring phát hiện target worker xuống nhưng chưa có alert tương ứng; API health vẫn `ok` khi worker dừng. Simulator chưa chứng minh tự phục hồi sau Redis outage. Compose có chính sách tự restart container nhưng chưa kiểm tra crash tự động hoặc rollback deploy lỗi. Các kết quả hiện có cho thấy stack khôi phục được sau một số thao tác restart thủ công, không đủ để kết luận về phục hồi job đang chạy hay rollback khi deploy thất bại.
