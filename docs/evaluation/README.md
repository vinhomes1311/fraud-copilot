# Báo cáo đánh giá hệ thống

Đo ngày 02/12/2026 trên model `xgb-20261121163243`, ngưỡng phân luồng
LOW < 0.0072 ≤ MEDIUM < 0.30 ≤ HIGH (chọn trên validation, `recommended_triage`).
Báo cáo trả lời các mục chất lượng phân luồng, phân tích bỏ sót, latency, fail-safe
và phát hiện lúc chạy với nhãn về trễ trong đề (mục 4.2 và 6).

| Mục | Kết quả chính |
|---|---|
| [1. Chất lượng phân luồng](#1-chất-lượng-phân-luồng) | Test: 0.744% giao dịch vào review, bắt 98.3% gian lận, precision 51% |
| [2. Gian lận bị bỏ sót](#2-gian-lận-bị-bỏ-sót) | 36/2.145 gian lận bị xếp LOW; chúng giống giao dịch thường của chính thẻ |
| [3. Latency và khả năng xử lý](#3-latency-và-khả-năng-xử-lý) | p95 28–41 ms ở 20–40 TPS; tối đa khoảng 109 giao dịch/giây với 2 worker |
| [4. Fail-safe](#4-fail-safe) | 240/240 đầu vào sai hoặc lỗi ML bị chặn, 0 bị xếp LOW |
| [5. Phát hiện lúc chạy](#5-phát-hiện-lúc-chạy-với-nhãn-về-trễ) | 171.650 giao dịch có nhãn: recall 92.9% với ngưỡng cũ, 100% (20/20) với ngưỡng đúng |

## 1. Chất lượng phân luồng

Áp ngưỡng lên toàn bộ validation và test. Ngân sách review chung là 1% số giao dịch.

| | Validation | Test |
|---|---:|---:|
| Khoảng thời gian | 03/04 → 21/06/2020 (78.8 ngày) | 21/06 → 31/12/2020 (193.5 ngày) |
| Giao dịch / gian lận | 194.502 / 1.133 | 555.719 / 2.145 |
| LOW: giao dịch (tỉ lệ) / gian lận | 192.556 (99.00%) / 12 | 551.582 (99.26%) / 36 |
| MEDIUM: giao dịch (tỉ lệ) / gian lận | 811 (0.42%) / 24 | 1.988 (0.36%) / 93 |
| HIGH: giao dịch (tỉ lệ) / gian lận | 1.135 (0.58%) / 1.097 | 2.149 (0.39%) / 2.016 |
| **Medium + High: số case** | 1.946 (1.00%) · 24.7/ngày | **4.137 (0.744%) · 21.4/ngày** |
| Ngân sách 1% | 1.946 | 5.558 (dùng 74%) |
| **Recall Medium + High** | 98.94% | **98.32%** (2.109/2.145) |
| **Precision Medium + High** | 57.6% | **51.0%** (2.028 báo nhầm) |
| Gian lận bị xếp LOW | 12 | **36** |
| HIGH: recall / precision | 96.8% / 96.7% | 94.0% / 93.8% |
| Xếp hạng Top 1%: recall / precision | 98.94% / 57.6% | 98.97% / 38.2% |

- Trên test, hàng đợi review chỉ dùng 74% ngân sách. Nếu dùng đủ 1% (xếp hạng Top 1%) sẽ bắt thêm 14 gian lận (2.123 so với 2.109), đổi lại 1.421 case review nữa. Muốn hạ `low_max` để dùng hết ngân sách thì phải chọn lại trên validation, không chọn theo test.
- HIGH gần như toàn gian lận (precision 94%), nên analyst có thể xử lý HIGH trước, MEDIUM sau.

## 2. Gian lận bị bỏ sót

Trong 2.145 gian lận của test:
- **36** bị xếp LOW, tức không vào hàng đợi review.
- 129 có xác suất dưới ngưỡng F1 0.30, nhưng 93 trong số đó vẫn vào review ở mức MEDIUM.

| | HIGH (bắt và ưu tiên) | MEDIUM (bắt) | LOW (bỏ sót) |
|---|---:|---:|---:|
| Số gian lận | 2.016 | 93 | 36 |
| Xác suất trung vị | 0.9996 | 0.083 | 0.0018 |
| Số tiền trung vị | $503.51 | $95.52 | $51.77 |
| Tỉ lệ dưới $20 | 14.8% | 33.3% | 25.0% |
| Tỉ lệ lúc 22h–03h | 85.8% | 65.6% | 44.4% |
| Số tiền so với trung bình 7 ngày của thẻ (trung vị) | 2.82× | 0.97× | 0.60× |
| Giao dịch trong 24h trước (trung vị) | 4 | 3 | 2 |
| Thẻ chưa có giao dịch trước đó | 0.8% | 0% | 0% |
| Danh mục nhiều nhất | shopping_net, grocery_pos, misc_net | food_dining, misc_pos, home | personal_care (9), travel (5), food_dining, kids_pets, misc_net (4) |

Recall Medium + High thấp nhất theo nhóm:

| Danh mục | Recall | Số tiền | Recall | Giờ | Recall |
|---|---:|---|---:|---|---:|
| personal_care | 87.1% (61/70) | $20–100 | 91.5% (129/141) | 12h–17h | 92.2% (95/103) |
| travel | 87.5% (35/40) | < $20 | 97.3% (330/339) | 06h–11h | 94.0% (78/83) |
| food_dining | 92.6% (50/54) | $100–500 | 99.0% (623/629) | 18h–23h | 98.5% (1.187/1.205) |
| kids_pets | 93.8% (61/65) | ≥ $500 | 99.1–99.3% | 00h–05h | 99.3% (749/754) |

Yếu tố SHAP kéo điểm xuống nhiều nhất, đếm trong 3 yếu tố âm lớn nhất của mỗi ca bỏ sót: `category` (23/36), `transaction_hour` (20), `sum_amt_24h` (20), `amt` (12), `customer_age` (9).

Ví dụ các ca bỏ sót có xác suất cao nhất:

| Thời điểm | Số tiền | Danh mục | Xác suất | Yếu tố kéo xuống |
|---|---:|---|---:|---|
| 02/07 04:12 | $132.33 | food_dining | 0.00720 | sum_amt_24h, transaction_hour, std_amt_7d |
| 27/06 22:39 | $135.82 | food_dining | 0.00688 | amt, time_since_last_trans_sec, customer_age |
| 10/12 23:47 | $261.03 | home | 0.00638 | sum_amt_24h, time_since_last_trans_sec, std_amt_7d |
| 12/08 03:35 | $913.68 | shopping_net | 0.00623 | customer_age, category, sum_amt_24h |
| 20/09 09:22 | $879.72 | misc_net | 0.00591 | transaction_hour, category, city_pop |

**Nhận xét.** Gian lận được bắt chủ yếu là giao dịch lớn lúc đêm khuya, gấp nhiều lần mức chi tiêu thường của thẻ; đây là mẫu gian lận nổi bật trong Sparkov. Các ca bỏ sót ngược lại: số tiền vừa phải, thấp hơn mức trung bình 7 ngày của chính thẻ, xảy ra ban ngày, ở những danh mục ít gặp gian lận. Nói cách khác, chúng giống giao dịch bình thường của thẻ, và model hiện có không có tín hiệu để tách chúng ra.

Hướng có thể thử, chưa làm:
- Dùng phần ngân sách review còn dư, chọn trên validation.
- Thêm feature "lần đầu mua ở danh mục này" hoặc tỉ lệ gian lận theo danh mục/merchant, tính từ dữ liệu quá khứ.
- Dữ liệu là tổng hợp, nên không suy ra trực tiếp cho giao dịch thật (ASM-01).

## 3. Latency và khả năng xử lý

**Môi trường:** laptop i7-12700H (20 luồng), 15.7 GB RAM, Docker Desktop. Có 2 scoring-worker, mỗi worker xử lý 8 job song song; model chạy 1 luồng cho mỗi lần chấm. Trên máy không có tác vụ nặng khác chạy cùng. Lịch sử thẻ được nạp trước mỗi lượt đo.

Hai cách đo:
- **Latency trong worker** (`scoring_results.latency_ms`, cũng là số p95 trên dashboard): tính từ lúc worker nhận job, qua kiểm tra dữ liệu, tính feature, chấm ML, đến khi phân luồng xong.
- **Latency đầu-cuối**: từ lúc API nhận giao dịch đến lúc kết quả được ghi vào DB, **có tính thời gian chờ trong hàng đợi**. Đồng hồ máy host và DB đã được hiệu chỉnh lệch nhau.

| Tốc độ gửi | Giao dịch | Xử lý được | Trong worker p50 / p95 / p99 | Đầu-cuối p50 / p95 / p99 |
|---|---:|---:|---|---|
| 20 TPS | 2.000 | 20.0/giây | 18 / **28** / 32 ms | 21 / **46** / 56 ms |
| 40 TPS | 3.000 | 40.0/giây | 24 / **41** / 52 ms | 25 / **54** / 67 ms |
| 150 TPS (quá sức) | 4.000 | **109.3/giây** | 60 / 91 / 107 ms | 5.098 / **9.588** / 9.879 ms |

- **Mục tiêu p95 ≤ 500 ms** cho luồng kiểm tra dữ liệu → chấm ML → phân luồng **đạt với khoảng dư lớn**, miễn là tải thấp hơn khả năng xử lý (khoảng 109 giao dịch/giây với 2 worker).
- Khi gửi nhanh hơn khả năng xử lý, thời gian trong worker vẫn dưới 110 ms (p99), nhưng giao dịch phải xếp hàng: ở 150 TPS, p95 đầu-cuối là 9.6 giây. Số p95 trên dashboard không thấy được phần chờ này.
- So với trước khi tối ưu: 1 worker, model dùng mọi nhân CPU, có p95 843 ms ở 10 TPS. Số đo thay đổi theo tải của máy: đo trong lúc máy có tác vụ nặng khác thì p95 khoảng 110 ms ở 10–20 TPS.

**Latency tạo brief (đo riêng).** Hệ thống đang cấu hình `LLM_PROVIDER=stub` (mỗi brief giả lập 1 giây, 1 brief tại một thời điểm). Từ lúc tạo case đến lúc brief READY:

| Lượt đo | Số case | READY | p50 | p95 |
|---|---:|---:|---:|---:|
| 20 TPS | 45 | 45 | 1.7 s | 11.2 s |
| 40 TPS | 47 | 47 | 5.7 s | 19.9 s |
| 150 TPS | 20 | 20 | 2.2 s | 7.9 s |

Brief chạy ở hàng đợi riêng, nên không ảnh hưởng đến các số chấm điểm ở trên. Thời gian chủ yếu là chờ trong hàng đợi LLM (chỉ xử lý 1 brief mỗi lúc). Latency với model LLM thật đo bằng `benchmarks.compare_llm` (xem [benchmarks](../benchmarks/README.md)); số trên chỉ phản ánh phần đường ống quanh LLM.

## 4. Fail-safe

Gửi giao dịch thật qua gateway, mỗi loại lỗi 10 giao dịch. Yêu cầu: **100% đầu vào sai nghiêm trọng bị phát hiện và không bị xếp LOW**.

| Nhóm lỗi | Loại | Gửi | MANUAL_FALLBACK_UNSCORED | Vào hàng chờ thủ công | Xếp LOW |
|---|---|---:|---:|---:|---:|
| Thiếu trường bắt buộc | 10 trường: `trans_num`, `trans_date_trans_time`, `cc_num`, `merchant`, `category`, `amt`, `lat`, `long`, `merch_lat`, `merch_long` | 100 | 100 | 100 | 0 |
| Sai kiểu | `amt` là chữ, thời gian không phải ngày, `lat` là chữ | 30 | 30 | 30 | 0 |
| Ngoài khoảng | `cc_num` quá ngắn, `amt` âm / bằng 0 / > 1.000.000, `lat` 999, `long` −500, `merch_lat` 95 | 70 | 70 | 70 | 0 |
| Giá trị rỗng | `merchant` rỗng, `category` toàn dấu cách | 20 | 20 | 20 | 0 |
| Dịch vụ ML lỗi | Mọi lần chấm đều lỗi (3 lần thử mỗi giao dịch) | 10 | 10 | 10 | 0 |
| Dịch vụ ML chậm | Chậm 2.5 s, vượt `ML_JOB_TIMEOUT_S` = 2 s | 10 | 10 | 10 | 0 |
| **Tổng** | | **240** | **240 (100%)** | **240** | **0** |

- Mỗi lỗi đầu vào ghi đúng trường bị sai; lỗi dịch vụ ghi `_system`.
- **Đối chứng:** 20 giao dịch hợp lệ được chấm bình thường. 20 giao dịch hợp lệ có kèm `is_fraud` cũng được chấm bình thường, vì API đã bỏ nhãn trước khi đưa vào chấm (`fraud_label_leak_dropped_total` = 20).
- Các phần lỗi đầu vào được chạy hai lần, cả hai lần đều 220/220.

## 5. Phát hiện lúc chạy với nhãn về trễ

Simulator trên web replay fraudTest từ 21/06/2020, có nạp sẵn 7 ngày lịch sử thẻ từ fraudTrain. Nút "Send labels" trả nhãn thật về theo thứ tự cũ nhất trước, mỗi lần đủ 100 gian lận. Nhãn được lưu tách khỏi luồng chấm điểm, model và LLM không đọc được. Đến lúc đo, **171.650 giao dịch** (21/06 → 20/08/2020) đã có nhãn.

**Phát hiện khi đo:** DB đang chạy vẫn dùng ngưỡng **0.30 / 0.70** của model cũ (version 1). Migration `003` (0.0072 / 0.30) chưa từng được áp dụng cho DB này, vì migration không tự chạy. Migration đã được áp dụng lúc 09:34 UTC ngày 02/12 (version 2). Mỗi kết quả chấm điểm ghi version ngưỡng đã dùng, nên có thể tách:

| Ngưỡng | Giao dịch | Gian lận | Bắt được | **Recall** | Báo nhầm | Precision | Vào review | Offline tương ứng (test) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| v1: review khi ≥ 0.30 | 163.874 | 703 | 653 | **92.9%** | 39 | 94.4% | 0.42% | recall 94.0% ở ngưỡng 0.30 |
| v2: review khi ≥ 0.0072 | 7.776 | 20 | 20 | **100%** | 33 | 37.7% | 0.68% | recall 98.3%, vào review 0.74% |

- Kết quả lúc chạy khớp với offline ở cả hai bộ ngưỡng. Như vậy feature, model và phân luồng lúc chạy hoạt động giống lúc đánh giá.
- Mẫu v2 mới có 20 gian lận, nên recall 100% chưa đủ để kết luận chắc. Cần chạy simulator thêm để có nhiều gian lận hơn.
- Độ trễ nhãn (từ lúc chấm đến lúc có nhãn): p50 khoảng 3 giờ với v1 và 3 phút với v2. Đây là khoảng thời gian giữa lúc chạy simulator và lúc bấm nút.

Panel "Online Detection" trên Dashboard, tính trên 50.000 giao dịch có nhãn gần nhất:

![Online detection panel](online-detection-panel.png)

**Đề xuất:** cho API kiểm tra lúc khởi động. Nếu ngưỡng đang dùng khác `recommended_triage` của model đang nạp thì ghi cảnh báo, để không lặp lại việc chạy nhầm ngưỡng cũ.

## Cách chạy lại

```bash
# 1–2. Phân luồng và phân tích bỏ sót (dùng data/processed của lần train)
python -m ml_pipeline.routing_report --output reports/routing-report.json

# 3. Latency: cần hệ thống đang chạy và simulator trên web đã dừng
python -m benchmarks.scoring_load --start-row 400000 --rows 2000 --tps 20 \
  --history data/fraudTrain.csv --history data/fraudTest.csv --output reports/latency-20tps.json
#    lặp lại với --tps 40 --start-row 402000 --rows 3000 và --tps 150 --start-row 406000 --rows 4000

# 4. Fail-safe (--ml-faults tiêm lỗi cho mọi job: dừng simulator trên web trước)
python -m benchmarks.failsafe --copies 10 --ml-faults --output reports/failsafe-full.json
```

Hai script đo trên hệ thống thật tự xóa mọi giao dịch, case và dòng lịch sử chúng tạo ra. Mục 5 làm trên giao diện: chạy simulator trên web, bấm "Send labels" cho tới khi hết giao dịch chờ, rồi đọc panel hoặc tách theo version ngưỡng bằng SQL:

```sql
SELECT s.threshold_config_version, count(*) AS n, count(*) FILTER (WHERE g.is_fraud) AS frauds,
       count(*) FILTER (WHERE g.is_fraud AND s.risk_level <> 'LOW') AS caught,
       count(*) FILTER (WHERE NOT g.is_fraud AND s.risk_level <> 'LOW') AS false_alerts
FROM scoring_results s JOIN transactions t USING (txn_id) JOIN ground_truth_labels g USING (txn_id)
WHERE t.trace_id = t.txn_id GROUP BY 1;
```
