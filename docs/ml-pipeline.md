# Hiểu và làm chủ `ml_pipeline`

Đọc phần 1–3 để nắm bức tranh chung, phần 4 để chạy thử, rồi dùng phần 5 làm chỗ
tra cứu khi đọc code. Mọi lệnh chạy từ thư mục gốc của repo.

- [1. Bức tranh chung](#1-bức-tranh-chung)
- [2. Các hàm gọi nhau thế nào](#2-các-hàm-gọi-nhau-thế-nào)
- [3. Những khái niệm phải nắm](#3-những-khái-niệm-phải-nắm)
- [4. Cách chạy](#4-cách-chạy)
- [5. Từng file, từng hàm](#5-từng-file-từng-hàm)
- [6. Muốn sửa thì sửa ở đâu](#6-muốn-sửa-thì-sửa-ở-đâu)
- [7. Hạn chế và chỗ dễ nhầm](#7-hạn-chế-và-chỗ-dễ-nhầm)
- [8. Lộ trình đọc và câu hỏi tự kiểm tra](#8-lộ-trình-đọc-và-câu-hỏi-tự-kiểm-tra)

## 1. Bức tranh chung

`ml_pipeline` nhận CSV giao dịch, tạo feature, train XGBoost rồi đóng gói thành
**một file model** (gọi là *artifact*). Scoring worker nạp file này để chấm điểm.

```text
data/fraudTrain.csv + data/fraudTest.csv
        │  preprocessing.py   kiểm tra cột, tạo 24 feature, bỏ PII
        ▼
train 85% của fraudTrain │ validation 15% mới nhất │ test = fraudTest
        │  model.py           train XGBoost
        │  calibration.py     đổi raw score thành xác suất
        │  model.py           chọn ngưỡng, tính metric
        │  drift.py           lưu phân bố chuẩn
        ▼
data/models/fraud_xgboost.joblib   model để chấm điểm
data/models/fraud_xgboost.json     thông tin về model, người đọc được
        │
        ▼
scoring_worker → inference.py → load_artifact + explain.py
```

| File | Nhiệm vụ | Khi nào chạy |
|---|---|---|
| [config.json](../ml_pipeline/config.json) | Mọi tham số: đường dẫn, tỉ lệ chia, XGBoost, ngưỡng | |
| [config.py](../ml_pipeline/config.py) | Đọc và kiểm tra config | Đầu mỗi lần train/so sánh |
| [preprocessing.py](../ml_pipeline/preprocessing.py) | CSV thô → bảng feature, chia theo thời gian | Train, so sánh, đánh giá lại |
| [workflow.py](../ml_pipeline/workflow.py) | Điều phối cả quá trình train | `python -m ml_pipeline` |
| [model.py](../ml_pipeline/model.py) | Train, metric, ngưỡng, lưu/nạp artifact | Train và chấm điểm |
| [calibration.py](../ml_pipeline/calibration.py) | Raw score → xác suất | Train và chấm điểm |
| [drift.py](../ml_pipeline/drift.py) | Tạo phân bố chuẩn để phát hiện drift | Cuối lúc train |
| [explain.py](../ml_pipeline/explain.py) | Giải thích từng dự đoán (SHAP) | Khi chấm điểm |
| [candidates.py](../ml_pipeline/candidates.py) | Định nghĩa các model để so sánh | So sánh |
| [compare_models.py](../ml_pipeline/compare_models.py) | So sánh các model, ghi báo cáo | Chạy tay |
| [evaluate_artifact.py](../ml_pipeline/evaluate_artifact.py) | Đánh giá lại model đã có | Chạy tay |
| [\_\_main\_\_.py](../ml_pipeline/__main__.py) | Cho phép gõ `python -m ml_pipeline`; gọi `workflow.main()` | |

Nếu chỉ có thời gian đọc ba hàm: `run_pipeline` (workflow), `extract_features`
(preprocessing) và `train_model` (model).

**File nào import file nào** (mũi tên nghĩa là "dùng"):

```text
workflow          → config, preprocessing, model
model             → calibration, drift
drift             → explain (lấy FEATURE_LABELS), fraud_common.drift
explain           → calibration (lấy sigmoid)
candidates        → model
compare_models    → candidates, calibration, config, model, workflow
evaluate_artifact → model, preprocessing
```

## 2. Các hàm gọi nhau thế nào

### 2.1. Train: `python -m ml_pipeline`

```text
workflow.main
└─ run_pipeline
   ├─ load_config → _validate_config                    [config]
   ├─ prepare_datasets                                  [workflow]
   │  ├─ read_csv_safely  (train, test)                 [preprocessing]
   │  ├─ extract_features (train + test nối lại)        [preprocessing]
   │  │  ├─ validate_schema
   │  │  └─ compute_historical_features
   │  └─ chronological_train_validation_split           [preprocessing]
   ├─ ghi data/processed/{train,validation,test}.csv
   ├─ train_model                                       [model]
   │  ├─ evaluation_settings       config + giá trị mặc định
   │  ├─ split_features_target     tách X và y
   │  ├─ fit_xgboost
   │  │  ├─ build_preprocessor     impute + one-hot
   │  │  ├─ scale_pos_weight_for   trọng số cho lớp gian lận
   │  │  └─ XGBClassifier.fit      early stopping trên validation
   │  ├─ fit_calibrator            → LogitPlattCalibrator.fit   [calibration]
   │  ├─ select_threshold          ngưỡng có F1 cao nhất trên validation
   │  ├─ evaluate_model            chấm trên test → top_k_metrics
   │  ├─ recommend_triage_thresholds   → low_max, high_min
   │  ├─ build_drift_baseline      → numeric_spec / categorical_spec [drift]
   │  └─ evaluate_model            chấm trên validation
   └─ save_artifact                → _hash_files        [model]
```

### 2.2. Chấm một giao dịch khi hệ thống chạy

```text
scoring_worker/processor.py  _score
├─ compute_features            [scoring_worker/pipeline/features.py]  lịch sử thẻ lấy bằng SQL
├─ predict                     [scoring_worker/pipeline/inference.py]
│  ├─ _artifact → load_artifact            chỉ nạp một lần, giữ trong bộ nhớ
│  ├─ pipeline.predict_proba               → raw_model_score
│  ├─ calibrator.transform                 → calibrated_prob
│  └─ explain_prediction                   [explain]
│     ├─ feature_contributions             SHAP, gộp one-hot về cột gốc
│     ├─ display_value                     giá trị dễ đọc
│     └─ describe_feature                  câu giải thích
└─ route                       [scoring_worker/pipeline/routing.py]  LOW / MEDIUM / HIGH
```

### 2.3. So sánh model: `python -m ml_pipeline.compare_models`

```text
main → run_comparison
       ├─ load_config
       ├─ prepare_datasets, hoặc load_processed_datasets nếu có --use-processed
       ├─ compare_models
       │  ├─ với mỗi model: CANDIDATES[tên](...)   hàm fit_* trong candidates
       │  │  └─ _score → fit_calibrator → select_threshold → evaluate_model (val, test)
       │  ├─ ensemble: trung bình raw score các thành viên → _score
       │  └─ _rank                        xếp hạng theo PR-AUC trên test
       └─ write_reports → comparison_table, _markdown, _json_safe
```

`fit_xgboost_candidate` gọi lại đúng `fit_xgboost` của model production. Vì vậy
XGBoost trong bảng so sánh được train y như model đang dùng.

### 2.4. Đánh giá lại: `python -m ml_pipeline.evaluate_artifact`

```text
main → evaluate_artifact
       ├─ load_artifact
       ├─ build_test_features → extract_features (nối thêm lịch sử từ fraudTrain)
       ├─ predict_proba → calibrator.transform → evaluate_model
       └─ ghi báo cáo JSON
main → so với metric tối thiểu; không đạt thì thoát với lỗi
```

### 2.5. Giám sát drift

```text
Lúc train:  build_drift_baseline → nằm trong fraud_xgboost.json
Lúc chạy:   analyst_api/routes/monitoring.py  load_baseline
            → fraud_common/drift.py  evaluate_drift → psi
```

## 3. Những khái niệm phải nắm

### Ba loại điểm, đừng lẫn

| Tên | Là gì | Dùng để |
|---|---|---|
| `raw_model_score` | Đầu ra trực tiếp của XGBoost | Xếp hạng giao dịch |
| `calibrated_prob` | Raw score sau calibration | Hiển thị, so với ngưỡng |
| `contribution` | Đóng góp SHAP, đơn vị log-odds | Giải thích |

Raw score không phải xác suất. Khi train, lớp gian lận được nhân trọng số
`số hợp lệ / số gian lận` (khoảng 172 lần), nên raw score cao hơn thực tế.
Calibration sửa lại điều này:

```text
p = sigmoid(slope × logit(raw) + intercept)
```

`slope` dương nên thứ tự xếp hạng không đổi. Model `xgb-20261203101721` có slope
0.6531 và intercept −1.1116.

### Hai loại ngưỡng

| Ngưỡng | Nằm ở đâu | Tác dụng |
|---|---|---|
| `threshold` (0.50) | Trong artifact | Tính precision, recall, F1 khi đánh giá |
| `low_max` / `high_min` (0.004 / 0.50) | Bảng DB `threshold_configs` (migration `008`) | Phân luồng thật |

Train chỉ **đề xuất** `recommended_triage`; nó không tự sửa DB. Muốn áp dụng thì
xem [phần 6](#6-muốn-sửa-thì-sửa-ở-đâu).

- `high_min`: ngưỡng cho F1 cao nhất trên validation.
- `low_max`: mức để Medium + High chiếm khoảng 1% giao dịch validation, theo năng
  lực review chung của đề. Nếu mức đó không thấp hơn `high_min`, code lấy phân vị
  ứng với 1.5% thay thế.

Quy tắc: `prob >= high_min` là HIGH; `low_max <= prob < high_min` là MEDIUM; còn lại LOW.

### Chống leakage

- **Cửa sổ lịch sử** dùng `closed="left"`: không tính chính giao dịch đang xét.
- **Chia theo thời gian**, không xáo trộn: train là quá khứ, validation mới hơn,
  test mới nhất.
- **Test được nhìn lịch sử train.** Train và test được nối lại trước khi tạo
  feature, nên giao dịch đầu của test vẫn có lịch sử thẻ. Đây không phải leakage
  vì chỉ dùng dữ liệu quá khứ.
- **Cột định danh bị bỏ** sau khi tạo feature. `cc_num` chỉ dùng để gom giao dịch
  theo thẻ.
- Ngưỡng và calibration chỉ học từ validation. Test không được dùng để chọn gì.

### Vai trò của từng tập

| Tập | Số dòng | Dùng để |
|---|---:|---|
| train | 1.102.173 | Học cây; học impute và one-hot |
| validation | 194.502 | Early stopping, calibration, ngưỡng, baseline drift |
| test | 555.719 | Chỉ để báo cáo |

Validation bị dùng nhiều lần nên metric validation lạc quan. Khi báo cáo, lấy
`test_metrics`.

### 24 feature

| Nhóm | Feature |
|---|---|
| Giao dịch | `merchant`, `category`, `amt` |
| Khách hàng, địa điểm | `city_pop`, `customer_age`, `customer_merchant_distance_km` |
| Thời gian | `transaction_hour`, `transaction_dayofweek`, `is_weekend` |
| Tần suất | `time_since_last_trans_sec`, `trans_count_1h`, `trans_count_24h`, `trans_count_7d` |
| Giao dịch liền trước | `prev_amt`, `amt_to_prev_ratio`, `time_since_prev2_sec`, `prev_merchant_distance_km`, `speed_from_prev_kmh` |
| Chi tiêu | `sum_amt_24h`, `avg_amt_7d`, `std_amt_7d`, `max_amt_7d` |
| Tỉ lệ | `amt_to_avg_7d_ratio`, `amt_to_max_7d_ratio` |

Thẻ chưa có lịch sử: các cột lịch sử bằng 0, `time_since_last_trans_sec` và các
feature giao dịch liền trước bằng −1 (`time_since_prev2_sec` cần 2 giao dịch trước).
Tháng và ngày trong tháng **không** còn là feature từ model `xgb-20261203101721`:
model học thuộc lịch của giai đoạn train (bỏ đi tăng validation PR-AUC khoảng 0.001).
Lý do chọn bộ feature này: xem [thử nghiệm cải thiện model](evaluation/README.md#6-thử-nghiệm-cải-thiện-model).
Hai tỉ lệ chia cho `(trung bình + 1)` và `(lớn nhất + 1)` để tránh chia cho 0.

### Vì sao không dùng accuracy

Trên test chỉ 0.39% là gian lận. Model luôn đoán "hợp lệ" vẫn đạt 99.6% accuracy.
Vì vậy nhìn vào PR-AUC, precision, recall, F1 và Recall@Top1%.

### Bên trong artifact

`fraud_xgboost.joblib` là một dict:

| Khoá | Nội dung |
|---|---|
| `pipeline` | `preprocessor` + `model` (XGBClassifier) |
| `calibrator`, `calibration` | Đối tượng calibration và mô tả của nó |
| `threshold`, `recommended_triage` | Các ngưỡng nói trên |
| `feature_columns` | Tên và thứ tự 21 cột đầu vào |
| `model_version` | `xgb-<giờ UTC lúc train>` |
| `best_iteration` | Cây tốt nhất theo early stopping |
| `metrics`, `test_metrics` | Kết quả trên validation, trên test |
| `drift_baseline` | Phân bố chuẩn cho drift |
| `lineage` | Bản sao nội dung file `.json`, kèm mã băm file dữ liệu nguồn |

## 4. Cách chạy

### Chuẩn bị (một lần)

```powershell
python -m pip install -r requirements/base.txt
python -m pip install -r requirements/ml.txt   # thêm LightGBM, chỉ cần khi so sánh
```

Đặt `fraudTrain.csv` và `fraudTest.csv` của Kaggle vào `data/`.

### Tập trên dữ liệu nhỏ, không đụng model thật

Lưu đoạn sau thành `data/processed/make_learn.py` (thư mục này đã được Git ignore):

```python
import json
from pathlib import Path
import pandas as pd

out = Path("data/processed/learn")
out.mkdir(parents=True, exist_ok=True)
pd.read_csv("data/fraudTrain.csv", nrows=60000).to_csv(out / "train_raw.csv", index=False)
pd.read_csv("data/fraudTest.csv", nrows=20000).to_csv(out / "test_raw.csv", index=False)

cfg = json.loads(Path("ml_pipeline/config.json").read_text(encoding="utf-8"))
cfg["data"].update(train_file=str(out / "train_raw.csv"), test_file=str(out / "test_raw.csv"),
                   processed_dir=str(out / "processed"))
cfg["model"].update(artifact_path=str(out / "model.joblib"), n_estimators=100, early_stopping_rounds=20)
(out / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
```

```powershell
python data/processed/make_learn.py
python -m ml_pipeline --config data/processed/learn/config.json       # khoảng 15 giây
python -m ml_pipeline.compare_models --config data/processed/learn/config.json `
  --use-processed --fast --models xgboost,lightgbm --output-dir data/processed/learn/reports
```

Kết quả sẽ kém model thật nhiều vì ít dữ liệu. Mục đích là đặt breakpoint và xem
dữ liệu đi qua từng hàm.

### Lệnh thật

| Muốn | Lệnh | Ghi ra |
|---|---|---|
| Train lại | `python -m ml_pipeline` | **Ghi đè** `data/models/fraud_xgboost.*` và `data/processed/*.csv` |
| So sánh mọi model | `python -m ml_pipeline.compare_models --use-processed` | **Ghi đè** `reports/model-comparison.*` |
| So sánh vài model | thêm `--models xgboost,lightgbm` | như trên |
| Đánh giá lại model | `python -m ml_pipeline.evaluate_artifact` | `data/models/fraud_xgboost.evaluation.json` |
| Thêm baseline drift cho model cũ | `python -m ml_pipeline.drift` | **Ghi đè** artifact, không train lại |
| Test | `python -m pytest -q tests/ml_evaluation` | |

Lần chạy ngày 2026-11-21, train đầy đủ mất khoảng 18 phút và so sánh 6 model
khoảng 14 phút.

Trước khi train lại, sao lưu model:

```powershell
Copy-Item data\models\fraud_xgboost.* data\processed\
```

`--fast` giảm số cây hoặc số vòng lặp để thử nhanh; đừng dùng kết quả đó trong báo cáo.

### Sau khi train lại, theo thứ tự

1. Xem `test_metrics` và `recommended_triage` trong `fraud_xgboost.json`.
2. Chạy `python -m ml_pipeline.evaluate_artifact`; `metrics` phải khớp `stored_test_metrics`.
3. Nếu `recommended_triage` đổi, cập nhật các chỗ ở [phần 6](#6-muốn-sửa-thì-sửa-ở-đâu).
4. Cập nhật `model_version` và metric trong `reports/ml-model-baseline.json`.
5. Chạy `python -m pytest -q tests`.
6. Khởi động lại worker: `docker compose restart scoring-worker`.
7. Commit cả `.joblib` lẫn `.json`.

Bỏ bước 6 thì worker vẫn dùng model cũ trong bộ nhớ, còn API giám sát đã đọc
baseline của model mới.

### Tự chấm một giao dịch

Lưu thành `data/processed/try_one.py`, chạy bằng `$env:PYTHONPATH="."; python data/processed/try_one.py`:

```python
import pandas as pd
from ml_pipeline.explain import explain_prediction
from ml_pipeline.model import load_artifact, split_features_target

artifact = load_artifact("data/models/fraud_xgboost.joblib")
x, y = split_features_target(pd.read_csv("data/processed/test.csv", nrows=20000))
row = x[y == 1].iloc[[0]][artifact["feature_columns"]]      # một giao dịch gian lận

raw = artifact["pipeline"].predict_proba(row)[:, 1]
print("raw", raw[0], "calibrated", artifact["calibrator"].transform(raw)[0])
for factor in explain_prediction(artifact, row, row.iloc[0].to_dict()):
    print(factor["label"], "|", factor["reason"], "|", factor["share_pct"], "%")
```

## 5. Từng file, từng hàm

Tên bắt đầu bằng `_` là hàm phụ trong nội bộ file.

### config.py

| Thành phần | Làm gì |
|---|---|
| `PipelineConfig` | Dataclass chỉ đọc gồm `data`, `split`, `model`, `evaluation` |
| `load_config(path)` | Đọc JSON. Thứ tự ưu tiên: tham số → biến `ML_CONFIG_PATH` → `ml_pipeline/config.json` |
| `_validate_config` | Báo lỗi nếu thiếu phần, tỉ lệ chia sai hoặc `calibration_method` lạ |

Các mục trong `config.json`:

| Mục | Ý nghĩa |
|---|---|
| `data.train_file`, `test_file` | Có đủ hai file thì chạy chế độ `pre_split` |
| `data.single_file` | Chỉ dùng khi thiếu một trong hai file trên |
| `split.validation_ratio` | 0.15: phần mới nhất của train làm validation |
| `split.train_ratio` | 0.7: chỉ có tác dụng ở chế độ một file |
| `model.*` | Truyền thẳng vào `XGBClassifier`, trừ `artifact_path` |
| `evaluation.threshold_*` | Lưới tìm ngưỡng |
| `evaluation.top_fraction` | 0.01, tức Top 1% |
| `evaluation.calibration_method` | `platt` hoặc `isotonic` |

### preprocessing.py

| Hàm | Vào → ra | Làm gì |
|---|---|---|
| `read_csv_safely` | đường dẫn → bảng | Báo lỗi nếu thiếu hoặc rỗng; bỏ cột `Unnamed:` |
| `validate_schema` | bảng | Bắt buộc có nhãn, `amt`, `cc_num` và một cột thời gian |
| `extract_features` | bảng thô → bảng feature | Hàm chính: thời gian, tuổi, khoảng cách haversine, lịch sử, bỏ PII, làm sạch nhãn |
| `compute_historical_features` | bảng → bảng | Sắp theo thẻ và thời gian, tính cửa sổ 1h/24h/7 ngày |
| `chronological_split` | bảng → 3 bảng | Chia train/val/test cho chế độ một file |
| `chronological_train_validation_split` | bảng → 2 bảng | Chia 85/15 khi đã có file test riêng |
| `drop_internal_columns` | bảng → bảng | Hiện không nơi nào gọi |

`_sort_time` (để sắp thứ tự) và `_split_tag` (đánh dấu train/test) là cột tạm.
Chúng bị loại trước khi vào model.

### workflow.py

| Thành phần | Làm gì |
|---|---|
| `PreparedData` | Gói train, validation, test, nguồn dữ liệu |
| `prepare_datasets(config)` | Đọc CSV, tạo feature, chia tập |
| `load_processed_datasets(config)` | Đọc lại `data/processed/*.csv`, bỏ qua bước tạo feature |
| `run_pipeline(config_path)` | Chạy toàn bộ, trả về đường dẫn artifact |
| `main()` | Đọc `--config` từ dòng lệnh |

### model.py

| Hàm | Làm gì |
|---|---|
| `build_preprocessor(frame, scale_numeric, categorical_encoding)` | Số: điền trung vị. Chữ: điền giá trị hay gặp, rồi one-hot hoặc ordinal. Giá trị lạ không gây lỗi |
| `split_features_target` | Tách X, y; bỏ cột tạm |
| `evaluation_settings` | Gộp config với `DEFAULT_EVALUATION` |
| `scale_pos_weight_for` | Số hợp lệ / số gian lận |
| `fit_xgboost` | Train; dừng khi PR-AUC validation không tăng sau `early_stopping_rounds` cây |
| `train_model` | Nối mọi bước, trả về dict artifact |
| `select_threshold` | Thử từng ngưỡng trên lưới, lấy F1 cao nhất; bằng nhau thì lấy ngưỡng thấp hơn |
| `top_k_metrics` | Precision và recall nếu chỉ xem Top k% |
| `evaluate_model` | PR-AUC, precision, recall, F1, ROC-AUC, Brier, TP/FP/FN/TN, Top-k |
| `recommend_triage_thresholds` | Đề xuất `low_max`, `high_min` |
| `save_artifact` | Ghi `.joblib` và `.json` |
| `load_artifact` | Nạp và kiểm tra đủ khoá bắt buộc |
| `_threshold_grid`, `_best_iteration`, `_hash_files` | Hàm phụ |

Trong `evaluate_model`, ROC-AUC và Top-k dùng raw score. Precision, recall, F1,
Brier và `pr_auc` dùng xác suất đã calibrate; `pr_auc_raw` dùng raw score.

### calibration.py

| Thành phần | Làm gì |
|---|---|
| `logit`, `sigmoid` | Xác suất ↔ log-odds; `logit` chặn để không ra vô cực |
| `LogitPlattCalibrator.fit` | Hồi quy logistic một biến trên log-odds; báo lỗi nếu slope ≤ 0 |
| `.transform` / `.predict` | Áp dụng công thức (hai tên, một hàm) |
| `.describe` | Trả về method, slope, intercept |
| `fit_calibrator(raw, y, method)` | Tạo Platt hoặc isotonic |
| `describe_calibrator` | Mô tả calibrator bất kỳ để lưu |

Chọn Platt vì isotonic là hàm bậc thang: trên test nó chỉ cho 137 giá trị khác
nhau và 69% giao dịch gian lận cùng ra đúng 100%.

### explain.py

| Hàm | Làm gì |
|---|---|
| `explain_prediction` | Trả về tối đa 5 yếu tố, xếp theo độ lớn đóng góp |
| `feature_contributions` | Tính TreeSHAP; cộng các cột one-hot về `merchant`, `category` |
| `display_value` | Định dạng giá trị: `22:00`, `18.7 hours`, `1,935.19` |
| `describe_feature` | Viết câu giải thích, so với lịch sử của thẻ nếu có |
| `_numeric_value`, `_missing`, `_number`, `_amount`, `_plural`, `_duration` | Hàm phụ định dạng |

Mỗi yếu tố có `share_pct` (phần trăm trên tổng độ lớn đóng góp) và
`probability_without` (xác suất nếu bỏ đóng góp đó). `probability_without` chỉ là
ước lượng vì bỏ qua tương tác giữa các feature.

SHAP phải dùng cùng số cây với `predict_proba` (tham số `iteration_range`). Thiếu
nó, tổng đóng góp không khớp điểm thật.

### drift.py

| Hàm | Làm gì |
|---|---|
| `numeric_spec` | Chia bin theo phân vị, lưu tỉ lệ kỳ vọng mỗi bin |
| `categorical_spec` | Tỉ lệ từng loại, tối đa 30 loại |
| `build_drift_baseline` | Baseline cho 16 feature và điểm đã calibrate |
| `attach_baseline` | Thêm baseline vào artifact cũ |
| `main` | Dòng lệnh của `attach_baseline` |

Phần so sánh khi hệ thống chạy nằm ở
[fraud_common/drift.py](../fraud_common/drift.py): PSI dưới 0.10 là ổn định,
0.10–0.25 lệch vừa, từ 0.25 lệch mạnh.

### candidates.py

| Thành phần | Làm gì |
|---|---|
| `FitContext` | Seed, tham số XGBoost, cờ `fast` |
| `FittedCandidate` | Kết quả fit; `predict_raw` là hàm cho raw score |
| `CandidateUnavailable` | Lỗi khi thiếu thư viện; model đó bị bỏ qua |
| `rule_based_scores`, `fit_rule_based` | Luật tay theo số tiền, giờ khuya, tỉ lệ so với trung bình, tần suất |
| `fit_logistic_regression` | Có chuẩn hoá số, `class_weight="balanced"` |
| `fit_random_forest` | Ordinal encoding, 300 cây |
| `fit_lightgbm` | One-hot, early stopping |
| `fit_xgboost_candidate` | Gọi lại `fit_xgboost` |
| `CANDIDATES`, `ENSEMBLES`, `DISPLAY_NAMES` | Bảng tra tên → hàm, ensemble → thành viên, tên → nhãn hiển thị |

### compare_models.py

| Hàm | Làm gì |
|---|---|
| `compare_models` | Fit từng model, chấm, ghép ensemble; một model lỗi không làm dừng các model khác |
| `_score` | Calibrate, chọn ngưỡng, chấm: giống nhau cho mọi model |
| `_rank` | Xếp theo PR-AUC test, tính chênh lệch so với XGBoost |
| `comparison_table` | Bảng giống notebook |
| `write_reports` | Ghi JSON, CSV, Markdown |
| `run_comparison`, `main` | Nối mọi bước; dòng lệnh |
| `_status_row`, `_split_summary`, `_markdown`, `_markdown_table`, `_json_safe` | Hàm phụ |

### evaluate_artifact.py

| Hàm | Làm gì |
|---|---|
| `build_test_features` | Tạo feature cho test, có thể nối lịch sử trước đó |
| `evaluate_artifact` | Chấm lại model, ghi báo cáo JSON |
| `main` | Kiểm tra metric tối thiểu: PR-AUC 0.90, recall 0.80, precision 0.80, F1 0.85 |

## 6. Muốn sửa thì sửa ở đâu

| Muốn | Sửa |
|---|---|
| Đổi tham số XGBoost | `config.json` → `model`, rồi train lại |
| Đổi tỉ lệ validation | `config.json` → `split.validation_ratio` |
| Đổi năng lực review 1% | `config.json` → `evaluation.top_fraction` |
| Đổi calibration | `config.json` → `evaluation.calibration_method` |
| Thêm metric | `evaluate_model`; muốn hiện trong bảng thì thêm ở `comparison_table` |
| Đổi câu giải thích | `describe_feature`, `display_value` |

**Thêm một feature**, sửa đủ các chỗ rồi train lại:

1. Lúc train: `extract_features` hoặc `compute_historical_features`.
2. Lúc chạy: `compute_features` trong
   [scoring_worker/pipeline/features.py](../scoring_worker/pipeline/features.py).
   Tên và công thức phải giống hệt.
3. Giải thích: `FEATURE_LABELS`, `display_value`, `describe_feature`.
4. Nếu muốn giám sát: `DRIFT_FEATURES`.
5. Thêm test.

Quên bước 2 thì không có lỗi nào báo ra: cột thiếu thành rỗng, được điền giá trị
thay thế, và điểm sai một cách âm thầm.

**Thêm một model so sánh:** viết `fit_ten_model(...)` trả về `FittedCandidate`,
thêm vào `CANDIDATES` và `DISPLAY_NAMES`. Không cần sửa `compare_models.py`.

**Áp dụng ngưỡng mới:**

- Hệ thống đang chạy: admin gọi `PUT /api/v1/admin/threshold-config`, worker nhận
  sau tối đa 30 giây.
- Mặc định trong repo: sửa seed ở [db/init.sql](../db/init.sql), thêm migration
  mới trong `db/migrations`, sửa `DEFAULT_THRESHOLDS` ở
  [routing.py](../scoring_worker/pipeline/routing.py). Một test kiểm tra các nơi này khớp nhau.

## 7. Hạn chế và chỗ dễ nhầm

- **Replay trên DB trống:** thẻ chưa có lịch sử nên model báo động nhiều. Mô phỏng
  trên 5.000 dòng cuối của fraudTest với lịch sử bị xoá cho tỉ lệ review khoảng 61%.
  Dùng `--history-csv` của simulator để nạp sẵn lịch sử trước khi replay
  (xem [simulator/history.py](../simulator/history.py)).
- **Giao dịch cùng thẻ gửi quá sát nhau** có thể được chấm trước khi giao dịch liền
  trước nó được ghi vào DB, vì nhiều job chạy song song. Lúc đó lịch sử thiếu đúng
  giao dịch ấy.
- **Log không hiện số dòng.** `run_pipeline` ghi số dòng qua `extra=...` nhưng định
  dạng log không in trường này, nên màn hình chỉ có `datasets_prepared`. Tên model
  trong `fitting_candidate` cũng vậy.
- **CI không chấm lại model.** Job "ML quality gate" chỉ đọc số trong
  `reports/ml-model-baseline.json`. Muốn kiểm tra thật phải chạy `evaluate_artifact`.
- **`model-service` không nằm trên đường chấm điểm chính.** Scoring worker gọi
  `predict` trực tiếp trong tiến trình của nó.
- **Ngưỡng tối thiểu của lưới là 0.05.** Logistic Regression và rule-based dừng ở
  đúng mức này, nên precision/recall/F1 của chúng chưa chắc là tốt nhất. PR-AUC
  không bị ảnh hưởng.
- **Nạp `.joblib` là chạy code.** Chỉ nạp file từ nguồn tin cậy.

## 8. Lộ trình đọc và câu hỏi tự kiểm tra

1. Chạy phần dữ liệu nhỏ, mở `model.json` sinh ra.
2. Đọc `run_pipeline`, rồi `prepare_datasets`.
3. Đọc `extract_features`, `compute_historical_features`; mở `processed/train.csv` đối chiếu.
4. Đọc `train_model` từ trên xuống, nhảy vào từng hàm nó gọi.
5. Đọc `calibration.py`, rồi `explain_prediction`.
6. Đọc `compare_models` và `_score`.
7. Cuối cùng là `drift.py` và `evaluate_artifact.py`.

Bạn đã làm chủ khi trả lời được các câu sau:

<details><summary>Vì sao nối train và test trước khi tạo feature mà không bị leakage?</summary>
Cửa sổ chỉ nhìn về quá khứ và test nằm sau train theo thời gian. Test thấy lịch sử
train; train không thấy gì của test. Nhãn không tham gia tạo feature.
</details>

<details><summary>Bỏ closed="left" thì hỏng gì?</summary>
Giao dịch đang xét bị tính vào lịch sử của chính nó, ví dụ max_amt_7d luôn ≥ amt.
Feature lúc train sẽ khác lúc chạy.
</details>

<details><summary>Vì sao cần calibration khi đã có predict_proba?</summary>
scale_pos_weight làm raw score cao hơn xác suất thật. Ngưỡng và phần trăm hiển thị
cần xác suất đúng nghĩa.
</details>

<details><summary>Calibration Platt có làm đổi ROC-AUC hay Recall@Top1% không?</summary>
Không. Platt là hàm tăng nên giữ nguyên thứ tự.
</details>

<details><summary>Train lại xong, hệ thống có tự dùng ngưỡng mới không?</summary>
Không. Ngưỡng phân luồng nằm trong DB; artifact chỉ chứa đề xuất.
</details>

<details><summary>Vì sao so sánh 6 model như vậy là công bằng?</summary>
Cùng dữ liệu, cùng cách calibrate, cùng cách chọn ngưỡng trên validation, và chấm
test một lần bằng cùng một hàm _score.
</details>
