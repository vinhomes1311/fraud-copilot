# Báo cáo đánh giá hệ thống

Mục 1, 2 và 6 dùng model hiện tại `xgb-20261203101721` (đo ngày 03/12/2026), ngưỡng
phân luồng LOW < 0.004 ≤ MEDIUM < 0.50 ≤ HIGH (chọn trên validation, `recommended_triage`).
Mục 3–5 được đo ngày 02/12/2026 với model trước (`xgb-20261121163243`, ngưỡng 0.0072 / 0.30):
model mới chỉ thêm 5 feature đọc từ 2 giao dịch gần nhất nên latency và fail-safe không đổi
về bản chất; mục 5 cần chạy lại simulator với model mới để có số lúc chạy.

| Mục | Kết quả chính |
|---|---|
| [1. Chất lượng phân luồng](#1-chất-lượng-phân-luồng) | Test: 0.753% giao dịch vào review, bắt 98.9% gian lận, precision 51% |
| [2. Gian lận bị bỏ sót](#2-gian-lận-bị-bỏ-sót) | 23/2.145 gian lận bị xếp LOW (model trước: 36); đa số là giao dịch nhỏ, giống thói quen của thẻ |
| [3. Latency và khả năng xử lý](#3-latency-và-khả-năng-xử-lý) | p95 28–41 ms ở 20–40 TPS; tối đa khoảng 109 giao dịch/giây với 2 worker |
| [4. Fail-safe](#4-fail-safe) | 240/240 đầu vào sai hoặc lỗi ML bị chặn, 0 bị xếp LOW |
| [5. Phát hiện lúc chạy](#5-phát-hiện-lúc-chạy-với-nhãn-về-trễ) | 171.650 giao dịch có nhãn: recall 92.9% với ngưỡng cũ, 100% (20/20) với ngưỡng 0.0072 / 0.30 |
| [6. Thử nghiệm cải thiện model](#6-thử-nghiệm-cải-thiện-model) | Thêm feature giao dịch liền trước, bỏ tháng/ngày: test PR-AUC 0.9766 → 0.9827 |

## 1. Chất lượng phân luồng

Áp ngưỡng lên toàn bộ validation và test. Ngân sách review chung là 1% số giao dịch.

| | Validation | Test |
|---|---:|---:|
| Khoảng thời gian | 03/04 → 21/06/2020 (78.8 ngày) | 21/06 → 31/12/2020 (193.5 ngày) |
| Giao dịch / gian lận | 194.502 / 1.133 | 555.719 / 2.145 |
| LOW: giao dịch / gian lận | 192.557 / 8 | 551.535 / 23 |
| MEDIUM: giao dịch / gian lận | 829 / 29 | 2.139 / 123 |
| HIGH: giao dịch / gian lận | 1.116 / 1.096 | 2.045 / 1.999 |
| **Medium + High: số case** | 1.945 (1.00%) · 24.7/ngày | **4.184 (0.753%) · 21.6/ngày** |
| Ngân sách 1% | 1.946 | 5.558 (dùng 75%) |
| **Recall Medium + High** | 99.29% | **98.93%** (2.122/2.145) |
| **Precision Medium + High** | 57.8% | **50.7%** |
| Gian lận bị xếp LOW | 8 | **23** (model trước: 36) |
| HIGH: recall / precision | 96.7% / 98.2% | 93.2% / 97.8% |
| Xếp hạng Top 1%: recall / precision | 99.29% / 57.8% | 99.11% / 38.3% |

- So với model trước ở cùng khối lượng review (0.744% → 0.753%): recall Medium + High
  98.32% → 98.93%, số gian lận bị xếp LOW 36 → 23, HIGH chính xác hơn (precision 93.8% → 97.8%).
- Hàng đợi review vẫn dùng khoảng 75% ngân sách 1%; muốn hạ `low_max` để dùng hết thì
  phải chọn lại trên validation, không chọn theo test.

## 2. Gian lận bị bỏ sót

Trong 2.145 gian lận của test, **23** bị xếp LOW. 146 có xác suất dưới ngưỡng F1 0.50,
nhưng 123 trong số đó vẫn vào review ở mức MEDIUM.

| | HIGH (bắt và ưu tiên) | MEDIUM (bắt) | LOW (bỏ sót) |
|---|---:|---:|---:|
| Số gian lận | 1.999 | 123 | 23 |
| Xác suất trung vị | 0.9999 | 0.121 | 0.0005 |
| Số tiền trung vị | $493.98 | $111.17 | $21.42 |
| Tỉ lệ dưới $20 | 14.8% | 28.5% | 34.8% |
| Tỉ lệ lúc 22h–03h | 85.8% | 65.9% | 43.5% |
| Số tiền so với trung bình 7 ngày của thẻ (trung vị) | 2.79× | 1.34× | 0.59× |
| Giao dịch trong 24h trước (trung vị) | 4 | 2 | 1 |
| Danh mục nhiều nhất | shopping_net, grocery_pos, misc_net | misc_net, personal_care, food_dining | personal_care (6), travel (5), health_fitness (3) |

Recall Medium + High thấp nhất theo nhóm:

| Danh mục | Recall | Số tiền | Recall | Giờ | Recall |
|---|---:|---|---:|---|---:|
| travel | 87.5% (35/40) | $20–100 | 94.3% (133/141) | 12h–17h | 94.2% (97/103) |
| personal_care | 91.4% (64/70) | < $20 | 97.6% (331/339) | 06h–11h | 96.4% (80/83) |
| health_fitness | 94.2% (49/52) | ≥ $1.000 | 99.3% (274/276) | 18h–23h | 99.0% (1.193/1.205) |
| food_dining | 96.3% (52/54) | $100–1.000 | 99.6% | 00h–05h | 99.7% (752/754) |

Ví dụ các ca bỏ sót có xác suất cao nhất:

| Thời điểm | Số tiền | Danh mục | Xác suất | Yếu tố kéo xuống |
|---|---:|---|---:|---|
| 29/06 23:16 | $8.85 | travel | 0.00346 | max_amt_7d, category, amt_to_max_7d_ratio |
| 10/07 22:50 | $19.05 | kids_pets | 0.00341 | prev_amt, avg_amt_7d, max_amt_7d |
| 13/07 23:57 | $139.84 | food_dining | 0.00312 | amt, sum_amt_24h, customer_age |
| 27/08 22:48 | $20.91 | personal_care | 0.00309 | max_amt_7d, avg_amt_7d, amt |
| 23/08 07:00 | $1,054.16 | shopping_net | 0.00193 | transaction_hour, sum_amt_24h, customer_age |

**Nhận xét.** Gian lận được bắt chủ yếu là giao dịch lớn lúc đêm, gấp nhiều lần mức chi
tiêu thường của thẻ. Các ca bỏ sót còn lại phần lớn là **giao dịch nhỏ** (trung vị $21,
35% dưới $20), thấp hơn mức trung bình của chính thẻ và thường là giao dịch đầu tiên trong
ngày. Model mới bắt thêm 13 ca so với model trước, rải ở các mức tiền từ $20 đến $1.000
và nhiều nhất vào buổi tối; vì vậy trong số còn sót, tỉ trọng giao dịch nhỏ tăng lên. Dữ liệu là tổng hợp, nên không suy ra trực tiếp cho giao dịch thật (ASM-01).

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
- **Tiêm leakage trên demo:** mục Fault Injection có loại lỗi *Label leakage* gửi giao dịch hợp lệ kèm `is_fraud`. Response của API báo `label_leak_dropped: true`, payload trong hàng đợi không còn nhãn (kiểm tra tự động trong `test_fault_lab_label_leak_is_stripped_and_reported`), và giao dịch được chấm như khi không có nhãn.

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

## 6. Thử nghiệm cải thiện model

Mục tiêu: tìm cách cải thiện model trên bộ dữ liệu này, từ feature tới tham số.
**Quy trình:** chia dữ liệu giống production (bảng feature tái tạo khớp tuyệt đối với
`data/processed`); mọi lựa chọn chỉ dựa trên **validation**; test chỉ chạy **một lần** ở
cuối cho 3 ứng viên. Đo nhiễu trước: chỉ đổi seed đã làm validation PR-AUC dao động
±0.0003 và số gian lận sót trong top 1% ±2. 35 lượt train, XGBoost 8 luồng.

**Feature** (validation PR-AUC, baseline production 0.98708 = trung bình 3 seed):

| Thay đổi | PR-AUC | Sót top 1% | Kết luận |
|---|---:|---:|---|
| Thêm 5 feature giao dịch liền trước | 0.98979 (3 seed) | 10–12 | **+0.0027** |
| Bỏ tháng và ngày trong tháng | 0.98808 | 12 | **+0.0010**: model học thuộc lịch giai đoạn train |
| Cả hai | 0.99055 (3 seed) | 10–12 | **+0.0035**, chọn |
| + thói quen giờ giấc 30 ngày | 0.99082 (3 seed) | 9–11 | +0.0003, trong mức nhiễu, cần nạp 30 ngày lịch sử: không chọn |
| + cửa sổ 30 ngày, z-score số tiền | 0.9871–0.9904 | 10–12 | Không đáng kể |
| + feature theo danh mục 30 ngày | 0.98667 | 15 | Kém hơn |
| Bỏ `merchant` | 0.98608 | 14 | Kém hơn |
| `merchant`/`category` dạng categorical của XGBoost thay one-hot | 0.97686 | 18 | Kém hơn nhiều |

**Tham số** (trên bộ feature đã chọn, seed 42, mốc 0.99031): `subsample = colsample_bytree
= 1.0` tốt nhất (0.99167, sót 8; không còn phụ thuộc seed); `min_child_weight = 5` 0.99104;
`eta = 0.05` 0.99081 nhưng lâu gấp đôi; độ sâu 8 / 10, `lambda`, `gamma`, `colsample 0.5`
nằm trong mức nhiễu; độ sâu 4 (0.98902) và bỏ trọng số lớp (`scale_pos_weight = 1`,
0.98936) kém hơn rõ.

**Test (một lần):**

| | Production trước | Chỉ đổi feature | **Feature + tham số (chọn)** |
|---|---:|---:|---:|
| PR-AUC test | 0.97652 | 0.98135 | **0.98274** |
| Gian lận sót trong top 1% | 26 | 19 | 20 |
| Tỉ lệ vào review | 0.757% | 0.754% | 0.751% |
| Recall Medium + High | 98.32% | 98.74% | **98.93%** |
| Gian lận bị xếp LOW | 36 | 27 | **23** |
| Ở ngưỡng F1: TP / FP / FN | 1.973 / 89 / 172 | 2.004 / 70 / 141 | 1.992 / **47** / 153 |

Mức tăng trên validation (+0.0047) và test (+0.0062) cùng chiều. Trong các feature mới,
`prev_amt` đóng góp gần hết (5.4% tổng gain, đứng thứ 4); hai feature khoảng cách và
tốc độ gần như không dùng. Giải thích hợp lý (chưa kiểm chứng riêng): gian lận Sparkov
đến thành chuỗi trên cùng thẻ, nên giao dịch liền trước lớn bất thường giúp bắt các giao
dịch tiếp theo của chuỗi.

Phương án chọn được train lại bằng pipeline production thành `xgb-20261203101721`
(test PR-AUC 0.98272, Recall@Top1% 99.11%, 23 gian lận bị xếp LOW), ngưỡng mới 0.004 / 0.50
(migration `008`). Feature lúc chạy khớp offline 100% trên 1.000 giao dịch đầu fraudTest,
gồm cả 5 feature mới. Test đã dùng cho lần so sánh này, nên không dò thêm dựa trên test.

```bash
python ml_pipeline/experiments/exp_features.py . features.pkl          # bảng feature, ~1 phút
python ml_pipeline/experiments/exp_run.py features.pkl results.jsonl "onehot:prod+PREV-CAL@42,7,2024"
python ml_pipeline/experiments/exp_final.py features.pkl final.json   "A=onehot:prod" "C=onehot:prod+PREV-CAL|subsample=1.0,colsample_bytree=1.0"
```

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
